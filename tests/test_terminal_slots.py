"""Phase 2 hierarchical terminal slot engine. Offline; identifiers and counts are illustrative."""
import json

import pytest
from pydantic import ValidationError

from spatial_engine import (
    IntegrityError, ReferenceMismatchError, analyze_spatial, generate_terminal_slot_model, load_terminal_slot_model,
    localize_ferrule, localize_inspection, project_slots,
)
from spatial_engine.exceptions import SpatialInputError
from spatial_engine.slot_schemas import SlotIssueCode as K, TerminalSlot, TerminalSlotModel

from .spatial_helpers import dev, five_fuses, multipole_mcb, perception, three_terminal_groups, transform_perception


def model_for(p, **kw):
    kw.setdefault("reference_id", "golden-ref-1")
    kw.setdefault("reference_version", "3")
    return generate_terminal_slot_model(p, analyze_spatial(p), **kw)


def codes(m):
    return {i.code for i in m.quality.issues}


def admin(device, row, intervals, **kw):
    return {"reference_device_obs_id": device, "row": row, "confirmed_by": "admin", "confirmed_at": "2026-01-01",
            "terminals": [{"start": a, "end": b, **kw} for a, b in intervals]}


def x1_two_positions():
    return perception(dev([100, 300, 200, 600], "X1", upper=[("-X1-1", [108, 230, 142, 290]),
                                                             ("-X1-2", [158, 230, 192, 290])],
                          lower=[("-X1-1", [108, 610, 142, 670]), ("-X1-2", [158, 610, 192, 670])]))


def test_two_position_terminal_block_group_provisional():
    m = model_for(x1_two_positions())
    d = m.devices[0]
    assert d.reference_device_key == "REF-D01" and d.topology_profile == "terminal_block_group"
    assert [s.slot_id for s in d.slots()] == ["REF-D01-U01", "REF-D01-U02", "REF-D01-L01", "REF-D01-L02"]
    assert all(s.verification_status == "provisional" and not s.physical_terminal for s in d.slots())
    assert all(s.expected_ferrule_count is None and s.capacity is None for s in d.slots())
    assert m.quality.status == "provisional" and m.quality.auto_approved is False
    assert {K.MISSING_GEOMETRY, K.UNVERIFIED_SLOT_POSITIONS} <= codes(m)


def test_six_position_group_in_three_group_crop():
    m = model_for(three_terminal_groups())
    x9 = m.device("REF-D03")
    assert len(x9.upper.slots) == 6 and len(x9.lower.slots) == 6
    assert x9.upper.spacing.uniform is True
    assert [len(m.device(k).upper.slots) for k in ("REF-D01", "REF-D02")] == [2, 2]


def test_multipole_mcb_is_one_logical_device_with_pole_slots():
    m = model_for(multipole_mcb())
    assert len(m.devices) == 1 and m.devices[0].topology_profile == "mcb_logical_device"
    assert len(m.devices[0].upper.slots) == 3 and len(m.devices[0].lower.slots) == 3


def test_mcb_upper_without_observable_lower_is_allowed():
    up = [(f"p{i}", [210 + i * 100, 220, 290 + i * 100, 290]) for i in range(3)]
    p = perception(dev([200, 300, 500, 700], "Q1", "mcb", upper=up, lower=[("q", [210, 710, 290, 780])]))
    m = model_for(p)
    assert len(m.devices[0].upper.slots) == 3 and len(m.devices[0].lower.slots) == 1
    assert K.ROW_COUNT_ASYMMETRY in codes(m)
    assert next(i for i in m.quality.issues if i.code == K.ROW_COUNT_ASYMMETRY).severity == "info"


def test_independent_fuse_holders_have_separate_models():
    m = model_for(five_fuses())
    assert len(m.devices) == 5
    assert all(len(d.upper.slots) == 1 and len(d.lower.slots) == 1 for d in m.devices)
    assert all(d.topology_profile == "independent_fuse_holder" for d in m.devices)
    assert len({s.slot_id for d in m.devices for s in d.slots()}) == 10


def test_fuse_holder_with_two_upper_connections_is_not_forced_to_one():
    p = perception(dev([100, 300, 220, 600], "F1", "fuse", upper=[("a", [105, 220, 155, 290]),
                                                                  ("b", [165, 220, 215, 290])]))
    assert len(model_for(p).devices[0].upper.slots) == 2


def test_unequal_terminal_spacing_from_admin_definition():
    p = perception(dev([100, 300, 300, 600], "X5", upper=[("a", [106, 230, 134, 290]), ("b", [146, 230, 174, 290]),
                                                          ("c", [246, 230, 294, 290])], rows={"upper": "present",
                                                                                              "lower": "empty"}))
    m = model_for(p, admin_definitions=[admin("D01", "upper", [(0.0, 0.2), (0.2, 0.4), (0.7, 1.0)], capacity=2)])
    row = m.devices[0].upper
    assert row.slot_source == "administrator" and row.spacing.uniform is False
    assert [s.expected_ferrule_obs_ids for s in row.slots] == [["D01-U01"], ["D01-U02"], ["D01-U03"]]
    assert K.NONUNIFORM_SPACING in codes(m)


def test_multiple_ferrules_at_one_terminal_share_a_provisional_slot():
    p = perception(dev([100, 300, 300, 600], "X1", upper=[("-X1-1", [110, 230, 190, 290]),
                                                          ("-X1-1", [112, 165, 188, 225]),
                                                          ("-X1-2", [210, 230, 290, 290])]))
    slots = model_for(p).devices[0].upper.slots
    assert len(slots) == 2
    assert slots[0].observed_ferrule_count == 2 and slots[0].expected_ferrule_count is None


def test_admin_verified_definitions_yield_verified_reference():
    p = x1_two_positions()
    defs = [admin("D01", r, [(0.0, 0.5), (0.5, 1.0)], capacity=1, expected_ferrule_count=1) for r in ("upper", "lower")]
    m = model_for(p, admin_definitions=defs)
    assert m.quality.status == "verified" and m.quality.auto_approved is False
    s = m.slot("REF-D01-U02")
    assert s.verification_status == "admin_confirmed" and s.physical_terminal and s.capacity == 1
    assert s.expected_ferrule_obs_ids == ["D01-U02"]


def test_verified_pixel_geometry():
    geom = {"reference_device_obs_id": "D01", "row": "upper", "coordinate_space": "pixel", "method":
            "manual_measurement", "verified_by": "eng", "verified_at": "2026-01-01",
            "terminals": [{"start": 100.0, "end": 150.0}, {"start": 150.0, "end": 200.0}]}
    m = model_for(x1_two_positions(), verified_geometry=[geom])
    up = m.devices[0].upper
    assert up.slot_source == "verified_geometry" and [s.u_min for s in up.slots] == [0.0, 0.5]
    assert m.devices[0].lower.slot_source == "observed_ferrules" and m.quality.status == "provisional"


def test_overlapping_admin_slots_and_ambiguous_clusters_need_review():
    m = model_for(x1_two_positions(), admin_definitions=[admin("D01", "upper", [(0.0, 0.6), (0.4, 1.0)])])
    assert K.OVERLAPPING_SLOT_REGIONS in codes(m) and m.quality.status == "needs_review"
    p = perception(dev([100, 300, 200, 600], "X1", upper=[("a", [108, 230, 150, 290]), ("b", [140, 230, 192, 290])]))
    m2 = model_for(p)
    assert K.AMBIGUOUS_SLOT_CLUSTER in codes(m2)
    assert all("ambiguous_cluster" in s.uncertainty for s in m2.devices[0].upper.slots)


def test_incomplete_reference_visibility():
    p = perception(dev([100, 300, 200, 600], "X1", upper=[("a", [108, 230, 142, 290])],
                       rows={"upper": "partial", "lower": "not_visible"}))
    m = model_for(p)
    assert K.INCOMPLETE_ROW_VISIBILITY in codes(m) and m.quality.status == "needs_review"
    assert m.devices[0].lower.slots == []
    assert m.devices[0].upper.slots[0].visibility == "partial"


def test_missing_label_and_excluded_partial_device():
    partial = dev([300, 300, 400, 600], "X3", label=False, fraction=0.4, visibility="partial")
    p = perception(dev([100, 300, 200, 600], "X1", label=False, upper=[("a", [108, 230, 142, 290])]), partial)
    m = model_for(p)
    assert {K.MISSING_DEVICE_LABEL, K.PARTIAL_DEVICE_EXCLUDED} <= codes(m)
    assert [e.reference_device_obs_id for e in m.excluded_devices] == ["D02"]


def test_uncertain_ownership_is_reported():
    p = perception(dev([100, 300, 200, 600], "X1", upper=[("a", [170, 230, 230, 290])]),
                   dev([200, 300, 300, 600], "X2", upper=[("b", [220, 230, 280, 290])]))
    m = model_for(p)
    assert K.UNCERTAIN_FERRULE_OWNERSHIP in codes(m)
    assert m.device("REF-D01").upper.uncertain_ferrule_obs_ids == ["D01-U01"]
    assert m.device("REF-D01").upper.slots == []


def test_reference_version_mismatch_and_integrity():
    p = x1_two_positions()
    m = model_for(p)
    check = dict(expected_reference=("golden-ref-1", "4"))
    ins = analyze_spatial(p)
    with pytest.raises(ReferenceMismatchError):
        localize_inspection(m, ins, {"REF-D01": "D01"}, **check)
    other = model_for(p, reference_version="4")
    assert other.model_sha256 != m.model_sha256
    with pytest.raises(ReferenceMismatchError):
        localize_inspection(m, ins, {"REF-D01": "D01"}, expected_reference=other.reference)
    tampered = m.model_copy(deep=True)
    tampered.devices[0].upper.slots[0].u_max = 0.9
    with pytest.raises(IntegrityError):
        localize_inspection(tampered, ins, {"REF-D01": "D01"})
    with pytest.raises(ReferenceMismatchError):
        generate_terminal_slot_model(three_terminal_groups(), ins, reference_id="r", reference_version="1")


def test_stable_slot_identity():
    p = three_terminal_groups()
    a, b = model_for(p), model_for(p)
    assert a.model_sha256 == b.model_sha256 and a.verify_integrity()
    ids = {s.slot_id for d in a.devices for s in d.slots()}
    assert not ids & set(a.observation_ids)
    assert all(s.slot_id != s.expected_ferrule_obs_ids[0] for d in a.devices for s in d.slots())
    relabeled = perception(dev([100, 300, 200, 600], "ZZ", upper=[("q1", [108, 230, 142, 290]),
                                                                  ("q2", [158, 230, 192, 290])],
                               lower=[("q3", [108, 610, 142, 670]), ("q4", [158, 610, 192, 670])]))
    assert [s.slot_id for s in model_for(relabeled).devices[0].slots()] == \
        [s.slot_id for s in model_for(x1_two_positions()).devices[0].slots()]


def test_slot_id_contract():
    base = dict(reference_device_key="REF-D01", reference_device_obs_id="D01", row="upper", position_index=1,
                u_center=0.5, u_min=0.0, u_max=1.0, tolerance_u_min=0.0, tolerance_u_max=1.0, v_min=-1.0,
                v_max=0.4, connection_region_px=[0, 0, 1, 1], visibility="visible", evidence_source="observed_ferrules",
                verification_status="provisional", physical_terminal=False)
    TerminalSlot(slot_id="REF-D01-U01", **base)
    for bad in ("D01-U01", "REF-D01-L01", "REF-D02-U01"):
        with pytest.raises(ValidationError):
            TerminalSlot(slot_id=bad, **base)
    with pytest.raises(ValidationError):
        TerminalSlot(slot_id="REF-D01-U01", **{**base, "physical_terminal": True})
    with pytest.raises(ValidationError):
        TerminalSlot(slot_id="REF-D01-U01", **{**base, "verification_status": "admin_confirmed"})


def test_schema_round_trip(tmp_path):
    m = model_for(x1_two_positions(), admin_definitions=[admin("D01", "upper", [(0.0, 0.5), (0.5, 1.0)])])
    path = tmp_path / "slots.json"
    path.write_text(json.dumps(m.model_dump(mode="json")), encoding="utf-8")
    loaded = load_terminal_slot_model(path)
    assert loaded == m and loaded.verify_integrity()
    data = m.model_dump(mode="json")
    data["devices"][0]["device_label_text"] = "X7"
    with pytest.raises(IntegrityError):
        load_terminal_slot_model(data)
    data = m.model_dump(mode="json")
    data["observation_ids"].append("REF-D01-U01")
    with pytest.raises(ValidationError):
        TerminalSlotModel.model_validate(data)


def test_definition_validation():
    with pytest.raises(SpatialInputError):
        model_for(x1_two_positions(), admin_definitions=[admin("D09", "upper", [(0, 1)])])
    with pytest.raises(SpatialInputError):
        model_for(x1_two_positions(), admin_definitions=[admin("D01", "upper", [(0, 1)])] * 2)
    with pytest.raises(ValidationError):
        model_for(x1_two_positions(), admin_definitions=[admin("D01", "upper", [(0.5, 0.2)])])


def test_localization_in_a_different_crop_with_verified_slots():
    ref = x1_two_positions()
    defs = [admin("D01", r, [(0.0, 0.5), (0.5, 1.0)]) for r in ("upper", "lower")]
    m = model_for(ref, admin_definitions=defs)
    ins_p = transform_perception(ref, 2, 40, 20, 2100, 2100)
    ins = analyze_spatial(ins_p)
    res = localize_inspection(m, ins, {"REF-D01": "D01"}, expected_reference=m.reference)
    got = {l.obs_id: (l.status, l.selected_slot_id, l.confirmed) for l in res.localizations}
    assert got["D01-U01"] == ("localized", "REF-D01-U01", True)
    assert got["D01-L02"] == ("localized", "REF-D01-L02", True)
    assert res.slots_without_observation == [] and res.absence_confirmed is False
    proj = project_slots(m, "REF-D01", ins.frames[0].box_px)
    assert proj[0]["box_px"][0] == pytest.approx(240) and proj[0]["provisional"] is False


def test_missing_observation_is_not_an_empty_terminal():
    ref = x1_two_positions()
    m = model_for(ref, admin_definitions=[admin("D01", r, [(0.0, 0.5), (0.5, 1.0)]) for r in ("upper", "lower")])
    ins = analyze_spatial(perception(dev([100, 300, 200, 600], "X1", upper=[("-X1-1", [108, 230, 142, 290])],
                                         rows={"upper": "present", "lower": "present"})))
    res = localize_inspection(m, ins, {"REF-D01": "D01"})
    assert set(res.slots_without_observation) == {"REF-D01-U02", "REF-D01-L01", "REF-D01-L02"}
    assert res.absence_confirmed is False and res.defects_determined is False


def test_uncertain_observations_never_produce_confirmed_assignments():
    ref = x1_two_positions()
    m_ver = model_for(ref, admin_definitions=[admin("D01", "upper", [(0.0, 0.5), (0.5, 1.0)])])
    m_prov = model_for(ref)
    # Ambiguous spatial association near a neighbour boundary.
    amb = analyze_spatial(perception(dev([100, 300, 200, 600], "X1", upper=[("a", [168, 230, 228, 290])]),
                                     dev([200, 300, 300, 600], "X2", rows={"upper": "present", "lower": "present"})))
    a = amb.associations[0]
    assert a.status.value == "ambiguous"
    res = localize_inspection(m_ver, amb, {"REF-D01": "D01"})
    assert res.localizations and all(not l.confirmed for l in res.localizations)
    assert res.localizations[0].status == "association_not_confirmed"
    # Accepted association against provisional slots: candidate only.
    ok = analyze_spatial(ref)
    prov = localize_inspection(m_prov, ok, {"REF-D01": "D01"})
    assert all(l.status == "candidate_only" and not l.confirmed for l in prov.localizations)
    # Ferrule between two verified slots: ambiguous.
    slots = m_ver.devices[0].upper.slots
    mid = localize_ferrule(slots, reference_device_key="REF-D01", row="upper", ferrule_box_px=[135, 230, 165, 290],
                           device_box_px=[100, 300, 200, 600], association=ok.associations[0])
    assert mid.status == "ambiguous" and mid.selected_slot_id is None
    # Missing geometry.
    none = localize_ferrule(slots, reference_device_key="REF-D01", row="upper", ferrule_box_px=None,
                            device_box_px=[100, 300, 200, 600])
    assert none.status == "invalid_geometry"
    # Outside every slot tolerance.
    out = localize_ferrule(slots, reference_device_key="REF-D01", row="upper", ferrule_box_px=[250, 230, 280, 290],
                           device_box_px=[100, 300, 200, 600], association=ok.associations[0])
    assert out.status == "outside_slots"


def test_invalid_reference_without_eligible_devices():
    partial = dev([300, 300, 400, 600], "X3", label=False, fraction=0.4, visibility="partial")
    m = model_for(perception(partial))
    assert m.quality.status == "invalid" and K.NO_ELIGIBLE_DEVICES in codes(m)
