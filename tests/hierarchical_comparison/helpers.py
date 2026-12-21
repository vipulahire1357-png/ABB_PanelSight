"""Shared builders for Phase 4 tests (synthetic, offline)."""
from __future__ import annotations

from adaptive_verification.schemas import (
    AdaptiveConfig, Batch, CallRecord, Decision, Finding, Plan, Quality, Roi, Target, TaskDecision, VerificationEvidence,
)
from hierarchical_comparison import compare_hierarchical
from hierarchical_comparison.synthetic import DeviceSpec, ferrules, terminal_group

T = "2026-01-01T00:00:00Z"


def run(case, **kw):
    return compare_hierarchical(**{**case.kwargs, **kw}, created_at=T)


def codes(result, category=None):
    return sorted(f.code for f in result.findings if category is None or f.category == category)


def diagnostic_codes(result, category=None):
    """Read the original reason for incomplete evidence and public defect codes."""
    return sorted(f.supporting_evidence.get("diagnostic_code", f.code)
                  for f in result.findings if category is None or f.category == category)


def slot(result, slot_id):
    return next(s for d in result.devices for r in (d.upper, d.lower) if r for s in r.slots if s.slot_id == slot_id)


def device(result, key):
    return next(d for d in result.devices if d.reference_device_key == key)


def two_groups(up1=("-X1-1", "-X1-2"), up2=("-X2-1", "-X2-2"), lo1=(), lo2=(), labels=("X1", "X2")):
    return [terminal_group(100, 200, labels[0], list(up1), list(lo1)), terminal_group(200, 300, labels[1], list(up2), list(lo2))]


def fuses(texts=("F201", "F202", "F203", "F204", "F205"), *, labels=None, upper=None, lower=None, x0=100, pitch=60):
    out = []
    for i, label in enumerate(texts):
        x = x0 + i * pitch
        up = (upper[i] if upper else f"-{label}-1")
        lo = (lower[i] if lower else f"-{label}-2")
        out.append(DeviceSpec("fuse", (x, 300, x + pitch, 600), (labels[i] if labels else label),
                              upper=ferrules(x, x + pitch, 1, 220, 290, [up], margin=12),
                              lower=ferrules(x, x + pitch, 1, 610, 680, [lo], margin=12),
                              upper_positions=1, lower_positions=1))
    return out


def mcb(label="FCM10", up=("-FCM10-1", "-FCM10-3", "-FCM10-5"), lo=("-FCM10-2", "-FCM10-4", "-FCM10-6"), **kw):
    return DeviceSpec("mcb", (200, 300, 500, 700), label, upper=ferrules(200, 500, 3, 220, 290, list(up), margin=10),
                      lower=ferrules(200, 500, 3, 710, 780, list(lo), margin=10), upper_positions=3, lower_positions=3, **kw)


def verification(case, obs_id, *, text, outcome="resolved", review_required=False, task="ferrule_ocr"):
    """A Phase 3 record that satisfies the committed adaptive_verification integrity rules."""
    spatial = case.inspection_spatial
    perception = case.inspection_meta["original_perception"]
    box = next(o["box_px"] for d in perception["devices"] for o in [d["device_id"], *d["upper"], *d["lower"]]
               if o["obs_id"] == obs_id)
    x0, y0, x1, y1 = box
    sx0, sy0, sx1, sy1 = max(0, x0 - 10), max(0, y0 - 10), x1 + 10, y1 + 10
    q = Quality(blur_score=50.0, mean_brightness=120.0, dark_fraction=0.0, bright_fraction=0.0)
    target = Target(obs_id=obs_id, tasks=(task,), reasons=("UNREADABLE",), priority=1, anchor_px=tuple(box),
                    search_px=(sx0, sy0, sx1, sy1), region_px=(sx0, sy0, sx1, sy1), quality=q, decision="verify",
                    roi_id="R01", estimated_output_tokens=200)
    roi = Roi(roi_id="R01", source_box=(sx0, sy0, sx1, sy1), width=sx1 - sx0, height=sy1 - sy0,
              source_to_roi=((1.0, 0.0, -sx0), (0.0, 1.0, -sy0), (0.0, 0.0, 1.0)), png_sha256="0" * 64, png_bytes=1000,
              quality=q, target_ids=(obs_id,), angle_deg=0.0, scale=(1.0, 1.0))
    plan = Plan(source=spatial.source, spatial_sha256=spatial.spatial_sha256, config=AdaptiveConfig(enabled=True),
                targets=(target,), rois=(roi,), batches=(Batch(batch_id="B01", roi_ids=("R01",), target_ids=(obs_id,),
                                                                max_output_tokens=512),), clean_observations=0)
    plan = plan.model_copy(update={"plan_sha256": plan.digest()})
    finding = Finding(obs_id=obs_id, roi_id="R01", text=text, ocr_status="ok", box=(10.0, 10.0, 10.0 + x1 - x0, 10.0 + y1 - y0),
                      visibility="readable")
    dec = Decision(obs_id=obs_id, outcome=outcome, reason="visual_text_read", finding=finding, source_box_px=tuple(box),
                   review_required=review_required,
                   tasks=(TaskDecision(task=task, outcome=outcome, reason="visual_text_read", source_box_px=tuple(box),
                                       review_required=review_required),))
    ev = VerificationEvidence(source=spatial.source, spatial_sha256=spatial.spatial_sha256, plan=plan, decisions=(dec,),
                              calls=(CallRecord(batch_id="B01", outcome="ok", attempts=1),), needs_review=review_required)
    return ev.model_copy(update={"evidence_sha256": ev.digest()})
