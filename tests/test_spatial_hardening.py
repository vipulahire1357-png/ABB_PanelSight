"""Regression coverage for Phase 2 trust boundaries and evidence integrity."""
import hashlib
import io

import numpy as np
import pytest
from PIL import Image

from spatial_engine import (
    AssociationStatus as S, IntegrityError, ReferenceMismatchError, SpatialConfig, SpatialConfigError,
    SpatialInputError, analyze_spatial, check_reference, generate_terminal_slot_model, load_spatial_evidence,
    load_terminal_slot_model, localize_ferrule, localize_inspection, project_slots, save_spatial_evidence,
    verify_spatial_source,
)
from spatial_engine.annotation import annotate_spatial
from spatial_engine.cli import main
from spatial_engine.config import load_spatial_config
from spatial_engine.images import rgb_sha256

from .spatial_helpers import dev, perception


def sample():
    return perception(dev([100, 300, 200, 600], "X1", upper=[("a", [110, 230, 140, 290])],
                          lower=[("b", [110, 610, 140, 670])]))


def reference(p, **kwargs):
    return generate_terminal_slot_model(p, analyze_spatial(p), reference_id="ref", reference_version="1", **kwargs)


@pytest.mark.parametrize("change", ["association", "frame", "metrics", "source"])
def test_spatial_digest_rejects_changed_content(change):
    p = sample()
    ev = analyze_spatial(p)
    data = ev.model_dump(mode="json")
    if change == "association":
        data["associations"][0]["ocr_text"] = "changed"
    elif change == "frame":
        data["frames"][0]["device_type"] = "mcb"
    elif change == "metrics":
        data["metrics"]["processing_s"] += 1
    else:
        data["source"]["inspection_id"] = "other"
    with pytest.raises(SpatialInputError):
        load_spatial_evidence(data)
    tampered = ev.model_copy(deep=True)
    tampered.associations[0].ocr_text = "changed"
    with pytest.raises(IntegrityError):
        verify_spatial_source(tampered, p)
    with pytest.raises(IntegrityError):
        generate_terminal_slot_model(p, tampered, reference_id="r", reference_version="1")


def test_source_identity_and_configuration_are_bound():
    p = sample()
    cfg = SpatialConfig(weights={"horizontal": 2.0})
    ev = analyze_spatial(p, cfg)
    assert verify_spatial_source(ev, p)
    with pytest.raises(ReferenceMismatchError):
        generate_terminal_slot_model(p, ev, reference_id="r", reference_version="1")
    model = generate_terminal_slot_model(p, ev, reference_id="r", reference_version="1", config=cfg)
    with pytest.raises(ReferenceMismatchError):
        localize_inspection(model, ev, {"REF-D01": "D01"})
    assert localize_inspection(model, ev, {"REF-D01": "D01"}, config=cfg).localizations
    changed = p.model_copy(deep=True)
    changed.inspection_id = "other"
    assert not verify_spatial_source(ev, changed)


@pytest.mark.parametrize("raw", ['{"x":1,"x":2}', '{"x":NaN}', '{"x":Infinity}', "{bad"])
def test_invalid_json_is_rejected(raw):
    with pytest.raises(SpatialInputError):
        analyze_spatial(raw)


def test_coordinates_and_image_hash_are_validated():
    p = sample()
    p.devices[0].upper[0].box_px = [400, 230, 450, 290]
    with pytest.raises(SpatialInputError, match="coordinates"):
        analyze_spatial(p)
    p = sample()
    p.image.sha256 = "invalid"
    with pytest.raises(SpatialInputError, match="SHA-256"):
        analyze_spatial(p)


def test_error_or_missing_image_cannot_confirm_devices():
    p = sample()
    for change in ("error", "missing"):
        data = p.model_dump(mode="json")
        if change == "error":
            data["status"] = "ERROR"
        else:
            data["image"] = None
        ev = analyze_spatial(data)
        assert ev.summary.accepted == 0 and ev.needs_review
        assert all(f.eligibility != "eligible" for f in ev.frames)


@pytest.mark.parametrize("state", ["partial", "uncertain"])
def test_incomplete_rows_do_not_confirm(state):
    p = sample()
    p.devices[0].rows.upper = state
    ev = analyze_spatial(p)
    assert ev.associations[0].status == S.INSUFFICIENT_EVIDENCE
    model = generate_terminal_slot_model(p, ev, reference_id="r", reference_version="1")
    assert model.devices[0].upper.slots
    assert all(s.verification_status == "provisional" for s in model.devices[0].upper.slots)


def test_uncertain_provider_parent_is_not_corroboration():
    p = sample()
    o = p.devices[0].upper[0]
    o.association, o.candidate_parent_device_id, o.parent_device_id = "uncertain", "D01", None
    a = analyze_spatial(p).associations[0]
    assert a.status == S.GEOMETRY_SUPPORTED and a.provider_parent_device_id == "D01"


def test_low_visibility_device_and_duplicate_observations_cannot_confirm():
    p = sample()
    p.devices[0].visibility.status = "partial"
    p.devices[0].visibility.estimated_fraction = 0.5
    assert analyze_spatial(p).summary.accepted == 0
    p = sample()
    from inspection_engine.v2_schemas import IssueCode
    p.devices[0].upper[0].issues.append(IssueCode.DUPLICATE_DETECTION)
    assert analyze_spatial(p).associations[0].status == S.INSUFFICIENT_EVIDENCE


def test_config_is_strict_and_revalidated():
    with pytest.raises(SpatialConfigError):
        load_spatial_config({"weights": {"horizontal": True}})
    cfg = SpatialConfig()
    cfg.profiles["mcb"] = {"unknown": 1}
    with pytest.raises(SpatialConfigError):
        analyze_spatial(sample(), cfg)


def test_reference_definitions_require_bounds_and_provenance():
    p = sample()
    definition = {"reference_device_obs_id": "D01", "row": "upper", "confirmed_by": "admin",
                  "confirmed_at": "2026-01-01", "terminals": [{"start": -0.1, "end": 0.5}]}
    with pytest.raises(SpatialInputError, match="within"):
        reference(p, admin_definitions=[definition])
    definition["terminals"] = [{"start": 0.0, "end": 0.5}]
    definition["confirmed_by"] = " "
    with pytest.raises(ValueError):
        reference(p, admin_definitions=[definition])
    definition["confirmed_by"] = "admin"
    model = reference(p, admin_definitions=[definition])
    assert model.devices[0].upper.definition_provenance.reviewed_by == "admin"
    assert load_terminal_slot_model(model.model_dump(mode="json")) == model


def test_reference_projection_and_mapping_validate_integrity():
    p = sample()
    model = reference(p)
    ev = analyze_spatial(p)
    bad = model.model_copy(deep=True)
    bad.devices[0].device_label_text = "changed"
    with pytest.raises(IntegrityError):
        project_slots(bad, "REF-D01", [100, 300, 200, 600])
    with pytest.raises(SpatialInputError):
        localize_inspection(model, ev, {"REF-D01": "D99"})
    with pytest.raises(ReferenceMismatchError):
        check_reference(model, ("other", "1"))
    tampered = ev.model_copy(deep=True)
    tampered.frames[0].device_type = "mcb"
    with pytest.raises(IntegrityError):
        localize_inspection(model, tampered, {"REF-D01": "D01"})


def test_mapping_type_and_direct_localization_require_matching_evidence():
    p = sample()
    definition = {"reference_device_obs_id": "D01", "row": "upper", "confirmed_by": "admin",
                  "confirmed_at": "2026-01-01", "terminals": [{"start": 0.0, "end": 0.5}]}
    model = reference(p, admin_definitions=[definition])
    ev = analyze_spatial(p)
    a = ev.associations[0]
    result = localize_ferrule(model.devices[0].upper.slots, reference_device_key="REF-D01", row="upper",
                              ferrule_box_px=a.ferrule_box_px, device_box_px=[100, 300, 200, 600], association=a)
    assert not result.confirmed and result.status == "association_not_confirmed"
    other = perception(dev([100, 300, 200, 600], "Q", "mcb", upper=[("a", [110, 230, 140, 290])]))
    with pytest.raises(SpatialInputError, match="type"):
        localize_inspection(model, analyze_spatial(other), {"REF-D01": "D01"})


def test_bound_images_and_collision_safe_outputs(tmp_path):
    img = np.full((1000, 1000, 3), 120, np.uint8)
    p = sample()
    p.image.sha256 = rgb_sha256(img)
    ev = analyze_spatial(p)
    overlay = annotate_spatial(img, ev)
    assert overlay.shape == img.shape and np.all(img == 120)
    with pytest.raises(ReferenceMismatchError):
        annotate_spatial(np.zeros_like(img), ev)
    stream = io.BytesIO()
    Image.fromarray(img).save(stream, format="PNG")
    raw = stream.getvalue()
    p.image.sha256 = hashlib.sha256(raw).hexdigest()
    ev = analyze_spatial(p, image=raw)
    assert annotate_spatial(raw, ev).shape == img.shape
    with pytest.raises(ReferenceMismatchError):
        generate_terminal_slot_model(p, ev, reference_id="r", reference_version="1", reference_image=img)
    out = tmp_path / "spatial.json"
    save_spatial_evidence(ev, out)
    original = out.read_bytes()
    with pytest.raises(FileExistsError):
        save_spatial_evidence(ev, out)
    assert out.read_bytes() == original
    assert main(["analyze", str(out), "--out", str(out)]) == 2
    assert out.read_bytes() == original


def test_nested_overlapping_slots_are_all_marked():
    definition = {"reference_device_obs_id": "D01", "row": "upper", "confirmed_by": "admin",
                  "confirmed_at": "2026-01-01",
                  "terminals": [{"start": 0.0, "end": 1.0}, {"start": 0.1, "end": 0.2},
                                {"start": 0.8, "end": 0.9}]}
    model = reference(sample(), admin_definitions=[definition])
    assert all("overlapping_region" in s.uncertainty for s in model.devices[0].upper.slots)


def test_reference_boundary_uncertainty_blocks_slot_confirmation():
    p = perception(dev([100, 300, 200, 600], "X1", upper=[("a", [110, 230, 140, 290])],
                       boundary="ambiguous"))
    cfg = SpatialConfig(decision={"accept_on_ambiguous_boundary": True},
                        uncertainty={"ambiguous_boundary": 0.0})
    ev = analyze_spatial(p, cfg)
    assert ev.frames[0].reliability == "degraded"
    definition = {"reference_device_obs_id": "D01", "row": "upper", "confirmed_by": "admin",
                  "confirmed_at": "2026-01-01", "terminals": [{"start": 0.0, "end": 0.5}]}
    model = generate_terminal_slot_model(p, ev, reference_id="r", reference_version="1",
                                         admin_definitions=[definition], config=cfg)
    assert "unreliable_device_geometry" in model.devices[0].upper.slots[0].uncertainty
    assert not any(l.confirmed for l in localize_inspection(model, ev, {"REF-D01": "D01"},
                                                             config=cfg).localizations)
