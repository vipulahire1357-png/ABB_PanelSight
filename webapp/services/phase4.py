"""Application bindings for hierarchical evidence and administrator review."""
from __future__ import annotations

from django.conf import settings
from django.utils import timezone
from inspection_engine.v2_labels import label_assessment
from inspection_engine.v2_schemas import PerceptionV2
from spatial_engine import analyze_spatial, generate_terminal_slot_model, load_spatial_config
from spatial_engine.slot_schemas import AdminSlotDefinition

from ..models import ProjectAccess


def project_admin(user, project):
    # Local mode grants project access through projects_for().
    if not settings.PANELSIGHT_REQUIRE_AUTH and not user.is_authenticated:
        return True
    return bool(user.is_authenticated and user.is_active and
                (user.is_superuser or ProjectAccess.objects.filter(
                    project=project, user=user, role=ProjectAccess.Role.ADMINISTRATOR).exists()))


def review_actor(user):
    """Identify authenticated reviewers and explicitly mark local reviews as unverified."""
    if user.is_authenticated and user.is_active:
        return user.get_username()
    if not settings.PANELSIGHT_REQUIRE_AUTH and not user.is_authenticated:
        return "Local operator (unauthenticated)"
    raise PermissionError("An authenticated project administrator is required.")


def reference_label_errors(perception):
    p = PerceptionV2.model_validate(perception)
    partial = {d.obs_id for d in p.partial_devices}
    return [f"Resolve the yellow device identification label for {d.obs_id} before approval."
            for d in [*p.devices, *p.partial_devices]
            if label_assessment(d, partial=d.obs_id in partial) is not None]


def reference_evidence(perception, image, reference_id, version, definitions=(), verification=None):
    cfg = load_spatial_config()
    spatial = analyze_spatial(perception, cfg, image=image)
    _check_verification(verification, spatial)
    slots = generate_terminal_slot_model(perception, spatial, reference_id=str(reference_id),
        reference_version=str(version), admin_definitions=definitions, reference_image=image, config=cfg)
    return {"spatial_config": cfg.model_dump(mode="json"), "spatial": spatial.model_dump(mode="json"),
            "slot_model": slots.model_dump(mode="json"), "verification": verification}


def inspection_evidence(perception, image, reference_metadata, verification=None):
    from spatial_engine import load_spatial_evidence, load_terminal_slot_model
    phase = reference_metadata.get("phase4") or {}
    if not all(phase.get(k) for k in ("spatial_config", "spatial", "slot_model")):
        raise ValueError("The selected hierarchical reference lacks Phase 4 evidence. Create a new reference.")
    cfg = load_spatial_config(phase["spatial_config"])
    ref_spatial = load_spatial_evidence(phase["spatial"])
    slots = load_terminal_slot_model(phase["slot_model"])
    if ref_spatial.config_sha256 != cfg.sha256() or slots.config_sha256 != cfg.sha256():
        raise ValueError("The reference spatial configuration is inconsistent.")
    spatial = analyze_spatial(perception, cfg, image=image)
    _check_verification(verification, spatial)
    return {"spatial": spatial.model_dump(mode="json"), "spatial_config_sha256": cfg.sha256(),
            "verification": verification}


def _check_verification(value, spatial):
    if value is None:
        return
    from adaptive_verification.schemas import VerificationEvidence
    evidence = VerificationEvidence.model_validate(value)
    evidence.require_integrity()
    if evidence.source != spatial.source or evidence.spatial_sha256 != spatial.spatial_sha256:
        raise ValueError("Adaptive verification is bound to different perception or spatial evidence.")


def review_definitions(payload, user, project, perception):
    rows = payload.get("terminal_reviews", [])
    if not isinstance(rows, list) or len(rows) > 256:
        raise ValueError("Terminal reviews must be a bounded list.")
    if rows and not project_admin(user, project):
        raise PermissionError("An authenticated project administrator must confirm terminal configurations.")
    known = {d.obs_id for d in PerceptionV2.model_validate(perception).devices}
    result, seen = [], set()
    timestamp = timezone.now().isoformat()
    for row in rows:
        if not isinstance(row, dict) or row.get("confirmed", True) is not True:
            raise ValueError("A submitted terminal row was declined or is invalid.")
        key = (row.get("reference_device_obs_id"), row.get("row"))
        if key[0] not in known or key[1] not in ("upper", "lower") or key in seen:
            raise ValueError("Terminal review refers to an unknown or duplicate device row.")
        seen.add(key)
        definition = AdminSlotDefinition.model_validate({"reference_device_obs_id": key[0], "row": key[1],
            "terminals": row.get("terminals"), "confirmed_by": review_actor(user), "confirmed_at": timestamp})
        previous = 0.0
        for terminal in sorted(definition.terminals, key=lambda t: t.start):
            if (not 0 <= terminal.start < terminal.end <= 1 or terminal.start < previous or
                    terminal.capacity is None or terminal.expected_ferrule_count is None):
                raise ValueError("Confirm nonoverlapping positions, capacities and expected counts within the device.")
            previous = terminal.end
        result.append(definition)
    return result


def terminal_review_proposals(perception, image, *, evidence=None):
    """Proposals remain provisional until an administrator explicitly confirms each row."""
    phase = evidence or reference_evidence(perception, image, "draft", 1)
    from spatial_engine import load_terminal_slot_model
    model = load_terminal_slot_model(phase["slot_model"])
    rows = []
    for device in model.devices:
        for row in (device.upper, device.lower):
            rows.append({"device": device.reference_device_obs_id, "row": row.row,
                "terminals": [{"start": s.u_min, "end": s.u_max, "capacity": None,
                               "expected_ferrule_count": None} for s in row.slots]})
    return rows
