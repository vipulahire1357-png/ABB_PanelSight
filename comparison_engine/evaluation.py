"""Lightweight evaluation and benchmarking on labelled reference/inspection pairs.

The built-in generator produces SYNTHETIC scenarios only. Synthetic results show algorithmic
behaviour under controlled perturbations; they are not evidence of real-world industrial
performance. For real evaluation, supply manually labelled pairs through `evaluate()`.
"""
from __future__ import annotations

import copy
import math
import random
import statistics
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

from . import synthetic as syn
from .engine import ComparisonEngine, ComparisonOptions
from .schemas import ComparisonStatus

DEFECT_KINDS = ("none", "wrong", "missing", "extra", "swap", "device_id", "unreadable", "partial", "misdetected_device")
EXPECTED_STATUS = {"none": "PASS", "wrong": "FAIL", "missing": "FAIL", "extra": "FAIL", "swap": "FAIL", "device_id": "FAIL",
                   "unreadable": "INCOMPLETE", "partial": "INCOMPLETE", "misdetected_device": "PASS"}


@dataclass
class Scenario:
    name: str
    kind: str
    case: syn.Case
    expected_status: str
    expected_defects: Counter
    expected_positions: dict[tuple[str, int], str | None] = field(default_factory=dict)  # slot -> observed label


def _fit(H: np.ndarray, margin: int = 20) -> tuple[np.ndarray, tuple[int, int]]:
    corners = np.array([[0, 0, 1], [syn.BASE_W, 0, 1], [syn.BASE_W, syn.BASE_H, 1], [0, syn.BASE_H, 1]], float).T
    q = H @ corners
    xs, ys = q[0] / q[2], q[1] / q[2]
    H2 = syn.T(-xs.min() + margin, -ys.min() + margin) @ H
    return H2, (int(math.ceil(xs.max() - xs.min() + 2 * margin)), int(math.ceil(ys.max() - ys.min() + 2 * margin)))


def random_scenario(rng: random.Random, kind: str, index: int) -> Scenario:
    n_up, n_lo = rng.randint(3, 7), rng.randint(2, 6)
    up = [f"-D{index}-U{k + 1}" for k in range(n_up)]
    lo = [f"-D{index}-{k + 11}" for k in range(n_lo)]
    if kind == "extra":
        up[rng.randrange(1, n_up - 1)] = None
    ref = syn.Spec(upper=up, lower=lo, device_id=f"ID{index:03d}")
    ins = copy.deepcopy(ref)
    expected = Counter()
    insp_edit = None
    filled = [k for k, v in enumerate(ins.upper) if v]
    if kind == "wrong":
        k = rng.choice(filled); ins.upper[k] = ins.upper[k] + "X"; expected["WRONG_FERRULE_ID"] += 1
    elif kind == "missing":
        k = rng.choice(filled); ins.upper[k] = None; expected["MISSING_FERRULE"] += 1
    elif kind == "extra":
        k = next(i for i, v in enumerate(ins.upper) if v is None); ins.upper[k] = "-EXTRA"; expected["EXTRA_FERRULE"] += 1
    elif kind == "swap":
        a, b = rng.sample(filled, 2); ins.upper[a], ins.upper[b] = ins.upper[b], ins.upper[a]; expected["SWAPPED_FERRULES"] += 1
    elif kind == "device_id":
        ins.device_id = ins.device_id + "9"; expected["WRONG_DEVICE_ID"] += 1
    elif kind == "unreadable":
        def insp_edit(p):
            p["upper"][0].update(text=None, status="unreadable", issues=["observation_unreadable"])
    elif kind == "partial":
        ins.upper[-1] = None
        def insp_edit(p):
            p["rows"]["upper"] = "partial"
    elif kind == "misdetected_device":
        def insp_edit(p):
            b = p["device"]["box_px"]; w = b[2] - b[0]
            p["device"]["box_px"] = [max(0, b[0] - int(0.3 * w)), b[1], b[2] + int(0.3 * w), b[3]]
    scale = rng.uniform(0.6, 1.5)
    H = syn.T(rng.uniform(-60, 60), rng.uniform(-40, 40)) @ syn.R(rng.uniform(-3, 3)) @ syn.S(scale)
    if rng.random() < 0.3:
        H = syn.P(rng.uniform(-3e-4, 3e-4), rng.uniform(-2e-4, 2e-4)) @ H
    H, size = _fit(H)
    if kind == "misdetected_device":
        size = (min(size[0] + 400, 3000), size[1]); H = syn.T(200, 0) @ H
    case = syn.make_case(ref, ins, transform=H, out_size=size, insp_edit=insp_edit,
                         insp_original_edit=insp_edit, seed=index % 5 + 3)
    slots = {("upper", k + 1): v for k, v in enumerate(x for x, r in zip(ins.upper, ref.upper) if r is not None)}
    expected_positions = {}
    ref_filled = [k for k, v in enumerate(ref.upper) if v]
    for pos, k in enumerate(ref_filled, start=1):
        expected_positions[("upper", pos)] = ins.upper[k]
    for k, v in enumerate(ref.lower):
        expected_positions[("lower", k + 1)] = ins.lower[k]
    return Scenario(f"{kind}-{index}", kind, case, EXPECTED_STATUS[kind], expected, expected_positions)


def standard_scenarios(per_kind: int = 10, seed: int = 20261216) -> list[Scenario]:
    rng = random.Random(seed)
    out, index = [], 0
    for kind in DEFECT_KINDS:
        for _ in range(per_kind):
            index += 1
            out.append(random_scenario(rng, kind, index))
    return out


def _prf(tp: int, fp: int, fn: int) -> dict[str, Any]:
    return {"tp": tp, "fp": fp, "fn": fn,
            "precision": None if tp + fp == 0 else round(tp / (tp + fp), 4),
            "recall": None if tp + fn == 0 else round(tp / (tp + fn), 4)}

def outcome_metrics(confusion):
    n = sum(confusion.values())
    truth_fail = sum(v for (t, p), v in confusion.items() if t == "FAIL")
    truth_pass = sum(v for (t, p), v in confusion.items() if t == "PASS")
    false_pass, false_fail = confusion[("FAIL", "PASS")], confusion[("PASS", "FAIL")]
    predicted_fail = sum(v for (t, p), v in confusion.items() if p == "FAIL")
    automatic = sum(v for (t, p), v in confusion.items() if p in ("PASS", "FAIL"))
    correct_automatic = confusion[("PASS", "PASS")] + confusion[("FAIL", "FAIL")]
    return {
        "overall_status_accuracy": round(sum(v for (t, p), v in confusion.items() if t == p) / n, 4) if n else None,
        "false_pass_rate": round(false_pass / truth_fail, 4) if truth_fail else None,
        "false_fail_rate": round(false_fail / truth_pass, 4) if truth_pass else None,
        "defect_precision": round(confusion[("FAIL", "FAIL")] / predicted_fail, 4) if predicted_fail else None,
        "defect_recall": round(confusion[("FAIL", "FAIL")] / truth_fail, 4) if truth_fail else None,
        "automatic_coverage": round(automatic / n, 4) if n else None,
        "automatic_accuracy": round(correct_automatic / automatic, 4) if automatic else None,
        "incomplete_rate": round(sum(v for (t, p), v in confusion.items() if p in ("INCOMPLETE", "REVIEW")) / n, 4) if n else None,
        "error_rate": round(sum(v for (t, p), v in confusion.items() if p == "ERROR") / n, 4) if n else None,
        "counts": {"genuinely_defective": truth_fail, "genuinely_correct": truth_pass,
                   "false_pass": false_pass, "false_fail": false_fail, "automatic": automatic},
        "zero_false_pass_upper_95": round(1 - 0.05 ** (1 / truth_fail), 4) if truth_fail and not false_pass else None,
    }


def evaluate(scenarios: list[Scenario], engine: ComparisonEngine | None = None,
             options: ComparisonOptions | None = None) -> dict[str, Any]:
    engine = engine or ComparisonEngine()
    latencies, rows = [], []
    status_confusion: Counter = Counter()
    defect_counts = {c: Counter() for c in ("WRONG_FERRULE_ID", "MISSING_FERRULE", "EXTRA_FERRULE", "SWAPPED_FERRULES", "WRONG_DEVICE_ID")}
    corr_total = corr_ok = 0
    align_methods: Counter = Counter()
    for sc in scenarios:
        t0 = time.perf_counter()
        result = engine.compare(*sc.case.args(), options=options)
        latencies.append((time.perf_counter() - t0) * 1000)
        predicted = result.status.value
        status_confusion[(sc.expected_status, predicted)] += 1
        align_methods[result.alignment.method if result.alignment else "none"] += 1
        got = Counter(d.code for d in result.defects)
        for code, counts in defect_counts.items():
            e, g = sc.expected_defects.get(code, 0), got.get(code, 0)
            counts["tp"] += min(e, g); counts["fp"] += max(0, g - e); counts["fn"] += max(0, e - g)
        if sc.kind in ("none", "wrong", "missing", "swap", "device_id", "misdetected_device"):
            for p in [*result.upper, *result.lower]:
                truth = sc.expected_positions.get((p.row, p.position_index))
                corr_total += 1
                corr_ok += int((p.observed_label if p.observed_obs_id else None) == truth)
        rows.append({"scenario": sc.name, "expected": sc.expected_status, "predicted": predicted,
                     "defects": sorted(got.elements()), "alignment": result.alignment.method if result.alignment else None})
    n = len(scenarios)
    lat = sorted(latencies)
    return {
        "data": "synthetic (not representative of real-world industrial performance)",
        "scenarios": n,
        **outcome_metrics(status_confusion),
        "status_confusion": {f"{t}->{p}": v for (t, p), v in sorted(status_confusion.items())},
        "defect_detection": {code: _prf(c["tp"], c["fp"], c["fn"]) for code, c in defect_counts.items()},
        "correspondence_accuracy": round(corr_ok / corr_total, 4) if corr_total else None,
        "alignment_methods": dict(align_methods),
        "latency_ms": {"mean": round(statistics.fmean(lat), 3) if lat else None,
                       "median": round(statistics.median(lat), 3) if lat else None,
                       "p95": round(lat[min(len(lat) - 1, int(math.ceil(0.95 * len(lat))) - 1)], 3) if len(lat) >= 20 else None,
                       "max": round(lat[-1], 3) if lat else None},
        "per_scenario": rows,
    }
