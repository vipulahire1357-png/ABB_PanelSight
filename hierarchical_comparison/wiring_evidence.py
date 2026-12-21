"""Phase 5 evidence checks: wiring signature and absence-verification bindings."""
from __future__ import annotations

import copy

from spatial_engine.schemas import sha256_json

from .exceptions import EvidenceError
from .signature import WiringSignature
from .cache import cached_signature


def parse_signature(value) -> WiringSignature:
    if value is None:
        raise EvidenceError("MISSING_EVIDENCE", "The approved wiring signature is missing.")
    try:
        data = value.model_dump(mode="json") if hasattr(value, "model_dump") else copy.deepcopy(value)
        if isinstance(data, dict) and data.get("schema_version") != "panelsight.wiring_signature.v1":
            raise EvidenceError("UNSUPPORTED_SCHEMA", "Wiring signature schema is unsupported.")
        return cached_signature(data)
    except EvidenceError:
        raise
    except ValueError as exc:
        raise EvidenceError("INTEGRITY_FAILURE", "The wiring signature is malformed or modified.") from exc


def check_signature_binding(sig: WiringSignature, ev) -> None:
    r, ref = sig.reference, ev.reference
    meta = ref.metadata
    if r.reference_id != meta.get("golden_reference_id"):
        raise EvidenceError("REFERENCE_IDENTITY_MISMATCH", "The wiring signature belongs to a different Golden Reference.")
    if r.reference_version != str(meta.get("version")):
        raise EvidenceError("REFERENCE_VERSION_MISMATCH", "The wiring signature belongs to a different reference version.")
    checks = [
        (r.image_sha256 == ref.canonical_sha256, "canonical image"),
        (r.perception_sha256 == sha256_json(ref.perception.model_dump(mode="json")), "reviewed perception"),
        (r.original_perception_sha256 == sha256_json(ref.original.model_dump(mode="json")), "original perception"),
        (r.corrections_sha256 == sha256_json(list(meta.get("corrections", []))), "correction history"),
        (r.spatial_sha256 == ref.spatial.content_sha256(), "reference spatial evidence"),
        (r.slot_model_sha256 == ev.slot_model.model_sha256, "terminal slot model"),
        (r.spatial_config_sha256 == ev.spatial_config.sha256(), "spatial configuration"),
    ]
    for ok, what in checks:
        if not ok:
            raise EvidenceError("EVIDENCE_BINDING_MISMATCH", f"The wiring signature is not bound to the {what}.")
    if {d.device_obs_id for d in sig.devices} != {d.reference_device_obs_id for d in ev.slot_model.devices}:
        raise EvidenceError("EVIDENCE_BINDING_MISMATCH", "The wiring signature does not cover every modelled device.")
    bound = (ev.inspection.metadata.get("golden_reference") or {}).get("wiring_signature_sha256")
    if bound is not None and bound != sig.signature_sha256:
        raise EvidenceError("EVIDENCE_BINDING_MISMATCH", "The inspection is bound to a different wiring signature.")


def parse_absence(value, sig: WiringSignature, ev):
    if value is None:
        return None
    from adaptive_verification.absence import AbsenceVerificationEvidence
    try:
        data = value.model_dump(mode="json") if hasattr(value, "model_dump") else copy.deepcopy(value)
        absence = AbsenceVerificationEvidence.model_validate(data)
        absence.require_integrity()
    except (ValueError, TypeError) as exc:
        raise EvidenceError("INTEGRITY_FAILURE", "Absence verification evidence is malformed or modified.") from exc
    plan, insp = absence.plan, ev.inspection
    if (plan.inspection_id != insp.metadata.get("inspection_id") or plan.inspection_image_sha256 != insp.canonical_sha256
            or plan.inspection_perception_sha256 != insp.spatial.source.perception_sha256
            or plan.reference_id != sig.reference.reference_id or plan.reference_version != sig.reference.reference_version
            or plan.signature_sha256 != sig.signature_sha256
            or (plan.image_width, plan.image_height) != (insp.image.width, insp.image.height)):
        raise EvidenceError("EVIDENCE_BINDING_MISMATCH", "Absence verification is bound to other evidence.")
    positions = sig.position_ids()
    keys = {d.device_key for d in sig.devices}
    for t in plan.targets:
        if (t.kind == "ferrule_position" and t.target_id not in positions) or (t.kind != "ferrule_position" and t.target_id not in keys):
            raise EvidenceError("EVIDENCE_BINDING_MISMATCH", "Absence verification references an unknown target.")
    return absence
