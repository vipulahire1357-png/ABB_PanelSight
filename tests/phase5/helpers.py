from __future__ import annotations

import json

from hierarchical_comparison import compare_hierarchical
from hierarchical_comparison.synthetic import DeviceSpec, build_case, ferrules, terminal_group, with_signature

T = "2026-01-01T00:00:00Z"


def run(case, **kw):
    return compare_hierarchical(**{**case.kwargs, **kw}, created_at=T)


def v5(reference, inspection, *, tag, ownership=(), **kw):
    return with_signature(build_case(reference, inspection, admin=kw.pop("admin", False), tag=tag, **kw), reference,
                          ownership=ownership)


def codes(result, category=None):
    return sorted(f.code for f in result.findings if category is None or f.category == category)


def diagnostic_codes(result, category=None):
    """Read the original reason for incomplete evidence and public defect codes."""
    return sorted(f.supporting_evidence.get("diagnostic_code", f.code)
                  for f in result.findings if category is None or f.category == category)


def row(result, key, name):
    w = next(d for d in result.wiring if d.reference_device_key == key)
    return getattr(w, name)


def missing_ferrule_candidate(report):
    finding = next((f for f in report.findings if f.reason_code == "required_ferrule_not_observed"
                    or f.supporting_evidence.get("diagnostic_code") == "SUSPECTED_MISSING_FERRULE"), None)
    assert finding, [(f.code, f.reason_code, f.supporting_evidence) for f in report.findings]
    return {"kind": "ferrule_slot", "target": finding.slot_ids[0], "region": finding.projected_expected_box_px}


def tb(x0, x1, label, up, lo=(), **kw):
    return terminal_group(x0, x1, label, list(up), list(lo), **kw)


def two(up1=("-X1-1", "-X1-2"), up2=("-X2-1", "-X2-2"), lo1=("-X1-3", "-X1-4"), lo2=("-X2-3", "-X2-4"), labels=("X1", "X2")):
    return [tb(100, 200, labels[0], up1, lo1), tb(200, 300, labels[1], up2, lo2)]


def fuses(texts=("F201", "F202", "F203", "F204", "F205"), *, labels=None, upper=None, lower=None, x0=100, pitch=60):
    out = []
    for i, label in enumerate(texts):
        x = x0 + i * pitch
        up = upper[i] if upper else f"-{label}-1"
        lo = lower[i] if lower else f"-{label}-2"
        out.append(DeviceSpec("fuse", (x, 300, x + pitch, 600), labels[i] if labels else label,
                              upper=ferrules(x, x + pitch, 1, 220, 290, [up], margin=12),
                              lower=ferrules(x, x + pitch, 1, 610, 680, [lo], margin=12),
                              upper_positions=1, lower_positions=1))
    return out


def mcb(label="FCM10", up=("-FCM10-1", "-FCM10-3", "-FCM10-5"), lo=("-FCM10-2", "-FCM10-4", "-FCM10-6"), **kw):
    return DeviceSpec("mcb", (200, 300, 500, 700), label, upper=ferrules(200, 500, 3, 220, 290, list(up), margin=10),
                      lower=ferrules(200, 500, 3, 710, 780, list(lo), margin=10), upper_positions=3, lower_positions=3, **kw)


class FakeResponse:
    def __init__(self, text):
        self.text, self.truncated, self.attempts, self.retries, self.latency_s, self.usage = text, False, 1, 0, 0.01, None


class FakeClient:
    """Offline stand-in for the ABBY transport. Records every request; never touches the network."""

    def __init__(self, answer=None, raw=None):
        self.answer, self.raw, self.requests = answer, raw, []

    async def complete(self, **kw):
        self.requests.append(kw)
        if self.raw is not None:
            return FakeResponse(self.raw)
        ids = [json.loads(kw["text"].split("\n", 1)[1])[k]["target_id"] for k in range(len(kw["images"]))]
        return FakeResponse(json.dumps({"answers": [{"target_id": i, **self.answer} for i in ids]}))
