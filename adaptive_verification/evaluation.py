"""Diagnostics and evaluation against explicitly verified, observation-matched truth."""
from __future__ import annotations

from collections import Counter
from typing import Literal

from pydantic import Field, model_validator

from spatial_engine.engine import coerce_perception, require_spatial_integrity, source_ref
from spatial_engine.schemas import ACCEPTED_STATUSES

from .roi import area
from .schemas import Model, PixelBox, VerificationEvidence


def diagnostics(evidence: VerificationEvidence) -> dict:
    evidence.require_integrity()
    plan = evidence.plan
    fields = ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens", "total_tokens")
    usage = {}
    for field in fields:
        values = [getattr(c, field) for c in evidence.calls if getattr(c, field) is not None]
        usage[field] = {"reported_sum": sum(values) if values else None, "reported_calls": len(values)}
    return {
        "candidate_targets": len(plan.targets), "clean_observations": plan.clean_observations,
        "verified_targets": sum(t.decision == "verify" for t in plan.targets),
        "skipped_targets": dict(sorted(Counter(t.skip_reason for t in plan.targets if t.decision == "skip").items())),
        "roi_count": len(plan.rois), "png_bytes": sum(r.png_bytes for r in plan.rois),
        "transmitted_pixels": sum(r.width * r.height for r in plan.rois),
        "planned_completions": len(plan.batches),
        "started_completions": sum(c.outcome not in ("deadline", "budget") for c in evidence.calls),
        "http_attempts": sum(c.attempts for c in evidence.calls), "retries": sum(c.retries for c in evidence.calls),
        "http_attempts_complete": all(c.attempts_reported for c in evidence.calls),
        "api_latency_s": round(sum(c.latency_s for c in evidence.calls), 6),
        "call_outcomes": dict(sorted(Counter(c.outcome for c in evidence.calls).items())),
        "task_outcomes": dict(sorted(Counter(f"{t.task}:{t.outcome}" for d in evidence.decisions
                                            for t in d.tasks).items())),
        "token_usage": usage, "source_diagnostics": list(evidence.source_review_reasons),
        "stage_seconds": evidence.metrics.model_dump(mode="json"),
        "incomplete_evidence": any(d.outcome in ("conflict", "unresolved", "failed", "skipped")
                                   for d in evidence.decisions),
    }


class TruthTarget(Model):
    obs_id: str = Field(min_length=1)
    text: str | None = None
    box_px: PixelBox | None = None
    parent_device_obs_id: str | None = None
    row: Literal["upper", "lower"] | None = None
    label_visibility: Literal["readable", "unreadable", "empty", "occluded", "inconclusive"] | None = None
    device_visibility: Literal["visible", "partial", "uncertain"] | None = None
    boundary: Literal["clear", "ambiguous", "uncertain"] | None = None

    @model_validator(mode="after")
    def valid_box(self):
        if self.box_px and (min(self.box_px) < 0 or area(self.box_px) <= 0):
            raise ValueError("Ground-truth box must have positive area")
        return self


class VerificationTruth(Model):
    image_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    verified: Literal[True]
    targets: tuple[TruthTarget, ...]

    @model_validator(mode="after")
    def unique(self):
        if len({t.obs_id for t in self.targets}) != len(self.targets):
            raise ValueError("Ground-truth observation IDs must be unique")
        return self


def _iou(a, b):
    if not a or not b:
        return 0
    intersection = area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))
    return intersection / max(1, area(a) + area(b) - intersection)


def evaluate(truth: VerificationTruth, perception, spatial, evidence: VerificationEvidence, *, iou=0.5) -> dict:
    """Score matched observations. Reviewed proposals are reported separately."""
    if not 0 < iou <= 1:
        raise ValueError("IoU threshold must be in (0, 1]")
    truth = VerificationTruth.model_validate(truth.model_dump(mode="json"))
    evidence.require_integrity()
    p, s = coerce_perception(perception), require_spatial_integrity(spatial)
    if s.source != source_ref(p) or evidence.source != s.source or evidence.spatial_sha256 != s.spatial_sha256:
        raise ValueError("Evaluation evidence does not share the same source")
    if truth.image_sha256 != s.source.image_sha256:
        raise ValueError("Ground truth belongs to a different image")
    observations = {o.obs_id: o for o in p.observations()}
    devices = {d.obs_id: d for d in [*p.devices, *p.partial_devices]}
    associations = {a.obs_id: a for a in s.associations}
    decisions = {d.obs_id: d for d in evidence.decisions}
    if any(t.obs_id not in observations and t.obs_id not in devices for t in truth.targets):
        raise ValueError("Ground truth must reference known observation IDs")
    scores = {}
    for target in truth.targets:
        o, device = observations.get(target.obs_id), devices.get(target.obs_id)
        a, decision = associations.get(target.obs_id), decisions.get(target.obs_id)
        tasks = {t.task: t for t in decision.tasks} if decision else {}
        f = decision.finding if decision else None

        def score(metric, expected, baseline, task, proposal):
            if expected is None:
                return
            record = scores.setdefault(metric, {mode: Counter() for mode in ("primary", "accepted", "with_review")})
            td = tasks.get(task)
            for mode in record:
                value = baseline
                if mode != "primary" and td:
                    supported = td.outcome in ("confirmed", "resolved") and (mode == "with_review" or not td.review_required)
                    value = proposal if supported else None
                c = record[mode]
                c["known"] += 1
                if value is not None:
                    c["predicted"] += 1
                    correct = _iou(value, expected) >= iou if metric == "localization" else value == expected
                    c["correct"] += int(correct)
                    if mode != "primary" and baseline is not None and value != baseline:
                        baseline_correct = _iou(baseline, expected) >= iou if metric == "localization" else baseline == expected
                        c["false_corrections"] += int(baseline_correct and not correct)

        if o:
            norm = lambda v: " ".join(v.casefold().split()) if v else None
            text_task = "device_label" if o.kind == "device_label" else "ferrule_ocr"
            score("text", norm(target.text), norm(o.text) if o.status == "ok" else None,
                  text_task, norm(f.text) if f and f.ocr_status == "ok" else None)
            score("localization", target.box_px, o.box_px, "localization",
                  next((t.source_box_px for t in tasks.values() if t.task == "localization"), None))
            visibility = ({"present": "readable" if o.status == "ok" else "unreadable", "absent": "empty",
                           "not_visible": "occluded", "uncertain": "inconclusive"}.get(o.label_visibility))
            score("label_visibility", target.label_visibility, visibility, "device_label", f.visibility if f else None)
        if a:
            score("parent", target.parent_device_obs_id, a.selected_parent_device_id if a.status in ACCEPTED_STATUSES else None,
                  "association", f.parent_device_obs_id if f else None)
            score("row", target.row, a.selected_row if a.status in ACCEPTED_STATUSES else None,
                  "association", f.row if f else None)
        if device:
            score("device_visibility", target.device_visibility, device.visibility.status, "device_structure",
                  f.device_visibility if f else None)
            score("boundary", target.boundary, device.boundary, "device_structure", f.boundary if f else None)
    result = {}
    for metric, modes in scores.items():
        result[metric] = {}
        for mode, c in modes.items():
            result[metric][mode] = {"known": c["known"], "predicted": c["predicted"], "correct": c["correct"],
                "false_corrections": c["false_corrections"],
                "coverage": round(c["predicted"] / c["known"], 4) if c["known"] else None,
                "accuracy_overall": round(c["correct"] / c["known"], 4) if c["known"] else None,
                "accuracy_on_predictions": round(c["correct"] / c["predicted"], 4) if c["predicted"] else None}
    return {"matched_targets": len(truth.targets), "iou_threshold": iou, "metrics": result,
            "diagnostics": diagnostics(evidence), "scope": "observation_matched_only"}
