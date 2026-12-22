"""Phase 5 application bindings: wiring-signature approval, comparison inputs, bounded absence
verification and operator presentation. Business rules live in hierarchical_comparison and
adaptive_verification; this module only adapts Django identities, settings and persistence.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from pathlib import Path
from inspection_engine.issue_policy import is_technical, operator_finding

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

OPERATOR_NAMES = {
    "WRONG_DEVICE_ID": "Wrong device ID", "INSPECTION_INCOMPLETE": "Incomplete inspection",
    "WRONG_DEVICE_LABEL": "Wrong device ID", "MISSING_DEVICE_LABEL": "Missing device ID label",
    "SWAPPED_DEVICE_LABELS": "Swapped device ID labels", "WRONG_FERRULE_ID": "Wrong ferrule ID",
    "SWAPPED_FERRULES": "Swapped ferrules", "WRONG_TERMINAL_POSITION": "Incorrect ferrule position",
    "FERRULE_WRONG_ROW": "Ferrule on the wrong row", "FERRULE_WRONG_DEVICE": "Ferrule on the wrong device",
    "EXTRA_FERRULE": "Extra ferrule", "MISSING_FERRULE": "Missing ferrule", "MISSING_DEVICE": "Missing device",
    "EXTRA_DEVICE": "Extra device", "WRONG_DEVICE_TYPE": "Wrong device type",
    "UNREADABLE_FERRULE_ID": "Ferrule ID not readable", "UNREADABLE_DEVICE_LABEL": "Device ID not readable",
    "OCCLUSION": "Hidden from view", "SUSPECTED_MISSING_FERRULE": "Ferrule not seen - check",
    "OCR_CONFUSABLE": "ID characters need checking", "CONFLICTING_VERIFICATION_EVIDENCE": "Conflicting evidence",
    "COMPARISON_INCONCLUSIVE": "Required evidence could not be matched",
}


def _path_setting(name):
    value = getattr(settings, name, None)
    return Path(value) if value else None


def wiring_config():
    from hierarchical_comparison.wiring_config import load_wiring_config
    path = _path_setting("PANELSIGHT_WIRING_COMPARISON_CONFIG")
    return load_wiring_config(path) if path else load_wiring_config()


def absence_config():
    from adaptive_verification.absence import AbsenceConfig
    path = _path_setting("PANELSIGHT_ABSENCE_VERIFICATION_CONFIG")
    return AbsenceConfig.model_validate_json(path.read_bytes()) if path else AbsenceConfig()


def signature_required() -> bool:
    return bool(getattr(settings, "PANELSIGHT_REQUIRE_WIRING_SIGNATURE", True))


# ---------------------------------------------------------------- Golden Reference approval (Module I)
def approval_proposal(perception, crop_bytes, *, draft=None, evidence=None):
    """Proposal for the setup screen. Read-only; nothing is approved here."""
    from hierarchical_comparison.approval import wiring_proposal
    from .phase4 import reference_evidence
    source = draft.original_perception if draft and draft.verification else perception
    phase = evidence or reference_evidence(source, crop_bytes, "draft", 1, verification=draft.verification if draft else None)
    proposal = wiring_proposal(perception, phase["spatial"], phase["slot_model"], wiring_config=wiring_config())
    if draft:
        from django.core import signing
        proposal["token"] = signing.dumps(_approval_binding(draft, crop_bytes, phase, proposal), salt="panelsight.wiring.approval")
    return proposal


def _approval_binding(draft, crop_bytes, phase, proposal):
    data = {"draft": str(draft.id), "revision": draft.revision, "project": str(draft.project_id),
            "image": hashlib.sha256(crop_bytes).hexdigest(), "reviewed": draft.perception,
            "original": draft.original_perception, "corrections": draft.corrections,
            "spatial": phase["spatial"]["spatial_sha256"], "slots": phase["slot_model"], "config": phase["spatial_config"],
            "wiring_config": wiring_config().sha256(), "proposal": proposal}
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def reference_signature(payload, user, draft, phase4, reference_id, version):
    """Seal the approved wiring signature for a new reference version, or return None when not required."""
    from hierarchical_comparison.approval import approval_from_image_review
    from hierarchical_comparison.signature import build_wiring_signature
    from .phase4 import project_admin, review_actor
    if not isinstance(payload, dict) or "wiring_approval" not in payload:
        if signature_required():
            raise ValueError("Wiring configuration data is missing. Reload the reference and submit again.")
        return None
    if not project_admin(user, draft.project):
        raise PermissionError("An authenticated project administrator must approve the wiring configuration.")
    from django.core import signing
    try:
        token = signing.loads(payload["wiring_approval"].get("token", ""), salt="panelsight.wiring.approval")
    except (signing.BadSignature, AttributeError, TypeError) as exc:
        raise ValueError("The wiring review is stale or invalid. Reload the draft before approving.") from exc
    from .storage import draft_path
    crop = draft_path(draft.crop_image_path).read_bytes()
    # The proposal uses the same draft spatial binding as the review screen.
    from .phase4 import reference_evidence
    source = draft.original_perception if draft.verification else draft.perception
    draft_phase = reference_evidence(source, crop, "draft", 1, verification=draft.verification)
    from hierarchical_comparison.approval import wiring_proposal
    proposal = wiring_proposal(draft.perception, draft_phase["spatial"], draft_phase["slot_model"], wiring_config=wiring_config())
    if token != _approval_binding(draft, crop, draft_phase, proposal):
        raise ValueError("The wiring review changed. Reload and approve the current configuration.")
    approval = approval_from_image_review(payload, proposal, approved_by=review_actor(user),
                                          approved_at=timezone.now().isoformat(), allow_unresolved=True)
    signature = build_wiring_signature(
        reviewed_perception=draft.perception, original_perception=draft.original_perception,
        corrections=draft.corrections, spatial=phase4["spatial"], slot_model=phase4["slot_model"],
        reference_id=str(reference_id), reference_version=str(version), approval=approval,
        spatial_config=phase4["spatial_config"], wiring_config=wiring_config(), allow_unresolved=True)
    return {"wiring_signature": signature.model_dump(mode="json")}


def signature_sha(reference_metadata):
    sig = (reference_metadata.get("phase5") or {}).get("wiring_signature")
    return sig.get("signature_sha256") if isinstance(sig, dict) else None


# ---------------------------------------------------------------- comparison inputs
def comparison_extras(reference_metadata, inspection):
    signature = (reference_metadata.get("phase5") or {}).get("wiring_signature")
    absence = None
    if signature:
        from ..models import AbsenceVerificationRecord
        record = (AbsenceVerificationRecord.objects.filter(inspection=inspection, state=AbsenceVerificationRecord.State.COMPLETED)
                  .order_by("-created_at", "-id").values_list("evidence", flat=True).first())
        absence = record
    return {"wiring_signature": signature, "absence_verification": absence}


# ---------------------------------------------------------------- bounded absence verification (Module G)
def verify_absences(inspection_id, *, requested_by=None, client=None):
    """Run one bounded absence-verification stage for the current comparison and compare again.

    Returns the final comparison status. Makes no request when disabled, when the current
    report has no suspected absence, or when the same evidence was already verified.
    """
    from adaptive_verification.absence import build_absence_plan, execute_absence_plan
    from hierarchical_comparison.schemas_v2 import HierarchicalComparisonResultV2
    from .comparison import _prepare, compare_inspection
    from .reporting import parse_report
    from .comparison_policy import RECOMPARISON, record_policy_current
    from ..models import AbsenceVerificationRecord, Inspection
    cfg = absence_config()
    inspection = Inspection.objects.select_related("golden_reference__project", "current_comparison").get(pk=inspection_id)
    record = inspection.current_comparison
    if record and not record_policy_current(record):
        return RECOMPARISON
    if not cfg.enabled or record is None:
        return inspection.comparison_status
    report = parse_report(record.result)
    if not isinstance(report, HierarchicalComparisonResultV2) or report.signature is None or report.status.value != "INCOMPLETE":
        return inspection.comparison_status
    ref, evidence = _prepare(inspection)
    e = report.evidence
    if (e.reference_metadata_sha256 != ref.metadata_sha256 or
            e.inspection_metadata_sha256 != hashlib.sha256(evidence.metadata_bytes).hexdigest() or
            e.inspection_image_sha256 != hashlib.sha256(evidence.image_bytes).hexdigest() or
            report.signature.signature_sha256 != signature_sha(ref.metadata)):
        raise ValueError("The comparison changed. Recompare before verifying absence.")
    image = (inspection.perception or {}).get("image") or {}
    plan = build_absence_plan(report, image_width=int(image["original_width"]), image_height=int(image["original_height"]),
                              signature_sha256=report.signature.signature_sha256, inspection_id=str(inspection.id), config=cfg)
    if not plan.targets:
        return inspection.comparison_status
    try:
        with transaction.atomic():
            if not Inspection.objects.filter(pk=inspection.pk, current_comparison_id=record.pk).update(
                    comparison_status=inspection.comparison_status):
                return inspection.comparison_status
            claim = AbsenceVerificationRecord.objects.create(inspection=inspection, plan_sha256=plan.plan_sha256,
                                                              requested_by=requested_by)
    except IntegrityError:
        existing = AbsenceVerificationRecord.objects.get(inspection=inspection, plan_sha256=plan.plan_sha256)
        if existing.state == AbsenceVerificationRecord.State.COMPLETED:
            return compare_inspection(inspection_id).status.value
        return inspection.comparison_status
    try:
        sealed = _execute(plan, evidence.image_bytes, client, execute_absence_plan)
        sealed.require_integrity()
        if sealed.plan.plan_sha256 != plan.plan_sha256:
            raise ValueError("Verification returned a different plan.")
        AbsenceVerificationRecord.objects.filter(pk=claim.pk, state=AbsenceVerificationRecord.State.CLAIMED).update(
            state=AbsenceVerificationRecord.State.COMPLETED, evidence_sha256=sealed.evidence_sha256,
            evidence=sealed.model_dump(mode="json"))
    except Exception:
        AbsenceVerificationRecord.objects.filter(pk=claim.pk).update(state=AbsenceVerificationRecord.State.FAILED)
        raise
    return compare_inspection(inspection_id).status.value


def _execute(plan, image_bytes, client, execute):
    if client is not None:
        return asyncio.run(execute(plan, image_bytes, client))
    from inspection_engine import AdvancedInspectionEngine, load_settings
    from .admission import admit
    from ..observability import measure
    engine_settings = load_settings()

    async def go():
        engine = AdvancedInspectionEngine(engine_settings)
        await engine.__aenter__()
        try:
            return await execute(plan, image_bytes, engine._client,
                                 deadline=time.monotonic() + engine_settings.total_deadline_s,
                                 secrets=engine_settings.secrets())
        finally:
            await engine.aclose()
    with admit(engine_settings.max_concurrency), measure("absence_verification"):
        return asyncio.run(go())


def compare_and_verify_safely(inspection_id) -> str:
    """Submission hook: comparison, then bounded absence verification only for an incomplete result caused by
    a suspected absence. Failures never change submitted evidence."""
    from .comparison import compare_inspection_safely
    status = compare_inspection_safely(inspection_id)
    if status != "INCOMPLETE":
        return status
    try:
        return verify_absences(inspection_id)
    except Exception:
        logger.exception("Absence verification failed for inspection %s", inspection_id)
        return status


# ---------------------------------------------------------------- presentation (Module J)
def wiring_presentation(report, *, technical=False):
    """Per device and row display data. Diagnostics are shown only in technical mode."""
    wiring = getattr(report, "wiring", None)
    if not wiring:
        return None
    findings = {f.finding_id: f for f in report.findings if operator_finding(f)}
    devices = {d.reference_device_key: d for d in report.devices}
    out = []
    for w in wiring:
        dev = devices.get(w.reference_device_key)
        rows = []
        for r in (w.upper, w.lower):
            reasons = sorted({"Recapture or reprocess the affected crop." for i in r.finding_ids
                              if i in findings and findings[i].category in ("incomplete", "review")})
            defects = sorted({OPERATOR_NAMES.get(findings[i].code, findings[i].code) for i in r.finding_ids
                              if i in findings and findings[i].category == "defect"})
            rows.append({"row": r.row, "status": {"MATCH": "MATCH", "MISMATCH": "DEFECT"}.get(r.status, "Incomplete"), "tone": {"MATCH": "pass", "MISMATCH": "defect"}.get(r.status, "operational"),
                         "expected_count": r.expected_count, "observed_count": r.observed_count,
                         "expected_sequence": r.expected_sequence, "observed_sequence": r.observed_sequence,
                         "path": r.path, "defects": defects, "reasons": reasons,
                         "ferrules": [{"position": index, "expected": f.expected_text, "observed": f.observed_text,
                                       "du": f.du, "dv": f.dv, "tol_u": f.tol_u, "tol_v": f.tol_v,
                                       "within": f.within_tolerance, "status": f.status,
                                       "status_label": {"PASS": "MATCH", "FAIL": "DEFECT"}.get(f.verdict.value, "Incomplete"),
                                       "tone": ("neutral" if is_technical(f.status) else
                                           {"PASS": "pass", "FAIL": "defect"}.get(f.verdict.value, "operational")),
                                       "why": [] if is_technical(f.status) else f.match_reasons} for index, f in enumerate(r.ferrules, 1)]})
        verdict = dev.verdict.value if dev else ""
        from .panel_results import device_anchor
        out.append({"device_key": w.reference_device_key, "anchor": device_anchor(w.reference_device_key),
                    "device_name": (dev.expected_device_type or "Device").replace("_", " ").title() if dev else "Device",
                    "verdict": {"PASS": "MATCH", "FAIL": "DEFECT"}.get(verdict, "Recapture required"),
                    "tone": {"PASS": "pass", "FAIL": "defect"}.get(verdict, "operational"),
                    "label": dev.label if dev else None,
                    "label_verdict": {"PASS": "MATCH", "FAIL": "DEFECT"}.get(dev.label.verdict.value if dev else "", "Incomplete"),
                    "rows": rows})
    return {"devices": out, "summary": report.wiring_summary,
            "diagnostics": [d.model_dump(mode="json") for d in report.diagnostics] if technical else []}
