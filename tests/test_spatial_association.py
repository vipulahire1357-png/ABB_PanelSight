"""Phase 2 deterministic spatial association. Offline; synthetic, illustrative identifiers."""
import json

import pytest

from spatial_engine import AssociationStatus as S, analyze_spatial
from spatial_engine.config import SpatialConfig
from spatial_engine.schemas import ACCEPTED_STATUSES, Reason as R

from .spatial_helpers import (
    by_obs, dev, fer, five_fuses, multipole_mcb, perception, three_terminal_groups, transform_perception,
)

PRESENT = {"upper": "present", "lower": "present"}


def X1(**kw):
    return dev([100, 300, 200, 600], "X1", **kw)


def X2(**kw):
    return dev([200, 300, 300, 600], "X2", **kw)


def accepted(ev):
    return [a for a in ev.associations if a.status in ACCEPTED_STATUSES]


def test_single_device_multipole_mcb():
    ev = analyze_spatial(multipole_mcb())
    assert len(ev.frames) == 1 and ev.frames[0].device_type == "mcb"
    assert all(a.status == S.PROVIDER_SUPPORTED and a.selected_parent_device_id == "D01" for a in ev.associations)
    assert [a.selected_row for a in ev.associations] == ["upper"] * 3 + ["lower"] * 3
    assert ev.summary.accepted == 6 and not ev.needs_review
    assert ev.connectivity_proven is False and ev.additional_ai_requests == 0


def test_three_adjacent_terminal_block_groups_have_independent_rows():
    ev = analyze_spatial(three_terminal_groups())
    assert ev.summary.accepted == ev.summary.ferrules == 20
    for a in ev.associations:
        assert a.selected_parent_device_id == a.obs_id.split("-")[0]
        assert a.selected_row == ("upper" if "-U" in a.obs_id else "lower")


def test_five_adjacent_fuse_holders():
    ev = analyze_spatial(five_fuses())
    assert len(ev.frames) == 5 and ev.summary.accepted == 10
    assert {a.selected_parent_device_id for a in ev.associations} == {"D01", "D02", "D03", "D04", "D05"}
    assert len(ev.boundary_zones) == 4


def test_ocr_text_never_determines_physical_owner():
    """Ferrule '-X2-1' physically above X1 belongs to X1; the OCR text must not move it to X2."""
    ev = analyze_spatial(perception(X1(upper=[("-X2-1", [120, 230, 180, 290])]), X2(rows=PRESENT)))
    a = by_obs(ev, "D01-U01")
    assert a.ocr_text == "-X2-1" and a.ocr_used_for_association is False
    assert a.status == S.PROVIDER_SUPPORTED and a.selected_parent_device_id == "D01"


def test_ocr_matching_device_label_does_not_rescue_wrong_physical_position():
    """Provider places '-X2-1' under X2 although it sits physically above X1 -> conflict, no silent move."""
    ev = analyze_spatial(perception(X1(rows=PRESENT), X2(upper=[("-X2-1", [120, 230, 180, 290])])))
    a = by_obs(ev, "D02-U01")
    assert a.status == S.CONFLICTING and a.selected_parent_device_id is None
    assert a.best_device_obs_id == "D01" and R.PROVIDER_PARENT_CONFLICT in a.reasons and a.needs_review


def test_association_is_invariant_to_ocr_text():
    def build(texts):
        return perception(X1(upper=[(texts[0], [120, 230, 180, 290])], lower=[(texts[1], [120, 610, 180, 670])]),
                          X2(upper=[(texts[2], [220, 230, 280, 290])], lower=[(texts[3], [220, 610, 280, 670])]))

    def strip(ev):
        data = ev.canonical_dict()
        for a in data["associations"]:
            a.pop("ocr_text")
        data.pop("source")
        return data

    a = analyze_spatial(build(["-X1-1", "-X1-2", "-X2-1", "-X2-2"]))
    b = analyze_spatial(build(["-X2-1", "-X2-2", "-X1-1", "-X1-2"]))
    c = analyze_spatial(build(["???", "Q", "-X9-9", "-X9-9"]))
    assert strip(a) == strip(b) == strip(c)


def test_equal_scores_remain_ambiguous_with_stable_tie_break():
    p = perception(X1(upper=[("a", [170, 230, 230, 290])]), X2(rows=PRESENT))
    runs = [analyze_spatial(p).associations[0] for _ in range(3)]
    a = runs[0]
    assert a.status == S.AMBIGUOUS and a.device_margin == 0 and a.selected_parent_device_id is None
    assert {R.DEVICE_MARGIN_TOO_SMALL, R.BOUNDARY_ZONE} <= set(a.reasons)
    assert all(r == a for r in runs) and a.candidates[0].device_obs_id == "D01"
    assert a.candidate_parent_device_ids == ["D01", "D02"]


def test_provider_agreement_cannot_break_a_geometric_tie():
    """Even when the provider names a parent, a geometric tie is never resolved by provider evidence."""
    cfg = SpatialConfig(decision={"boundary_zone_forces_ambiguity": False})
    p = perception(X1(rows=PRESENT), X2(upper=[("a", [170, 230, 230, 290])]))
    a = analyze_spatial(p, cfg).associations[0]
    assert a.provider_parent_device_id == "D02" and a.status == S.AMBIGUOUS


def test_incorrect_provider_parent_is_reported_not_reassigned():
    p = perception(X1(upper=[("a", [120, 230, 180, 290]), ("b", [220, 230, 280, 290])]), X2(rows=PRESENT))
    good, bad = by_obs(analyze_spatial(p), "D01-U01"), by_obs(analyze_spatial(p), "D01-U02")
    assert good.status == S.PROVIDER_SUPPORTED
    assert bad.status == S.CONFLICTING and bad.best_device_obs_id == "D02" and bad.selected_parent_device_id is None
    assert bad.original_parent_device_id == "D01"


def test_globally_unassigned_ferrule_gets_geometry_supported_association():
    p = perception(X1(rows=PRESENT), X2(rows=PRESENT), unassigned=[fer("-X2-5", [220, 230, 280, 290])])
    a = by_obs(analyze_spatial(p), "X01")
    assert a.location == "global.unassigned" and a.provider_parent_device_id is None
    assert a.status == S.GEOMETRY_SUPPORTED and (a.selected_parent_device_id, a.selected_row) == ("D02", "upper")


def test_globally_unassigned_far_from_devices_stays_unassigned():
    p = perception(X1(rows=PRESENT), unassigned=[fer("z", [800, 50, 860, 110])])
    a = by_obs(analyze_spatial(p), "X01")
    assert a.status == S.UNASSIGNED and a.needs_review and R.NO_PLAUSIBLE_DEVICE in a.reasons


def test_phase1_candidate_parent_is_considered_but_not_trusted():
    x3 = dev([500, 300, 600, 600], "X3", rows=PRESENT)
    p = perception(X1(upper=[("-X1-3", [520, 230, 580, 290])]), X2(rows=PRESENT), x3)
    obs = p.devices[0].upper[0]
    assert obs.association == "uncertain" and obs.candidate_parent_device_id == "D01"
    a = by_obs(analyze_spatial(p), "D01-U01")
    assert a.provider_parent_device_id == "D01" and a.original_parent_device_id is None
    assert R.PHASE1_UNCERTAIN_ASSOCIATION in a.reasons and a.status == S.CONFLICTING
    assert a.best_device_obs_id == "D03"
    rejected = [c for c in a.candidates if c.device_obs_id == "D01"]
    assert rejected and all(not c.passed_gates for c in rejected)


@pytest.mark.parametrize("x0, expected", [(165, S.AMBIGUOUS), (150, S.PROVIDER_SUPPORTED)])
def test_ferrule_near_adjacent_boundary(x0, expected):
    p = perception(X1(upper=[("a", [x0, 230, x0 + 60, 290])]), X2(rows=PRESENT))
    a = analyze_spatial(p).associations[0]
    assert a.status == expected
    if expected == S.AMBIGUOUS:
        assert R.BOUNDARY_ZONE in a.reasons


def test_angled_or_displaced_label_between_devices_is_ambiguous():
    p = perception(X1(upper=[("a", [178, 40, 238, 100])]), X2(rows=PRESENT))
    a = analyze_spatial(p).associations[0]
    assert a.status == S.AMBIGUOUS and a.selected_parent_device_id is None and a.connectivity_proven is False


def test_overlapping_device_regions_generate_competing_candidates():
    p = perception(dev([100, 300, 220, 600], "X1", upper=[("a", [185, 230, 235, 290])]),
                   dev([200, 300, 300, 600], "X2", rows=PRESENT))
    ev = analyze_spatial(p)
    assert any(i.code.value == "OVERLAPPING_DEVICES" for i in ev.issues)
    assert ev.boundary_zones[0].kind == "body_overlap"
    a = ev.associations[0]
    assert a.status == S.AMBIGUOUS and a.candidate_parent_device_ids == ["D01", "D02"]


def test_invalid_ferrule_box_is_invalid_geometry():
    d = X1(upper=[("a", [120, 230, 180, 290])])
    d["upper"].append(fer("b", [180, 290, 120, 230]))
    ev = analyze_spatial(perception(d))
    bad = next(a for a in ev.associations if a.ferrule_box_px is None)
    assert bad.status == S.INVALID_GEOMETRY and bad.needs_review and R.FERRULE_BOX_INVALID in bad.reasons
    assert all(not c.passed_gates for c in bad.candidates)


def test_invalid_device_box_cannot_anchor_associations():
    d = X1(upper=[("a", [120, 230, 180, 290])])
    d["box"] = None
    ev = analyze_spatial(perception(d))
    frame = next(f for f in ev.frames if f.box_px is None)
    assert frame.eligibility == "unusable" and frame.regions is None
    a = ev.associations[0]
    assert a.status == S.CONFLICTING and R.PROVIDER_PARENT_REJECTED_BY_GATES in a.reasons
    assert a.candidates[0].rejection_reasons == [R.DEVICE_BOX_INVALID]


def test_partial_device_competes_but_is_never_confirmed():
    partial = dev([200, 300, 300, 600], "X2", upper=[("a", [220, 230, 280, 290])], label=False, fraction=0.5,
                  visibility="partial")
    p = perception(X1(upper=[("b", [120, 230, 180, 290])]), partial)
    assert len(p.partial_devices) == 1
    ev = analyze_spatial(p)
    a = next(x for x in ev.associations if x.location == "partial.upper")
    assert a.status == S.INSUFFICIENT_EVIDENCE and R.BEST_DEVICE_NOT_ELIGIBLE in a.reasons
    near = perception(X1(upper=[("b", [168, 230, 228, 290])]), partial)
    b = next(x for x in analyze_spatial(near).associations if x.location == "device.upper")
    assert b.status == S.AMBIGUOUS and R.COMPETING_PARTIAL_DEVICE in b.reasons


def test_hidden_row_state_conflict_requires_review():
    p = perception(X1(upper=[("a", [120, 230, 180, 290])], lower=[("b", [120, 610, 180, 670])],
                      rows={"upper": "present", "lower": "not_visible"}))
    ev = analyze_spatial(p)
    assert by_obs(ev, "D01-U01").status == S.PROVIDER_SUPPORTED
    low = by_obs(ev, "D01-L01")
    assert low.status == S.CONFLICTING and R.ROW_STATE_CONFLICT in low.reasons


def test_hidden_lower_row_without_observations_is_not_invented():
    p = perception(X1(upper=[("a", [120, 230, 180, 290])], rows={"upper": "present", "lower": "not_visible"}))
    ev = analyze_spatial(p)
    assert len(ev.associations) == 1 and ev.associations[0].selected_row == "upper"


def test_multiple_ferrules_per_terminal_and_duplicate_ocr_are_independent():
    p = perception(dev([100, 300, 300, 600], "X1", upper=[("-X1-1", [110, 230, 190, 290]),
                                                          ("-X1-1", [110, 165, 190, 225]),
                                                          ("-X1-1", [210, 230, 290, 290])]))
    ev = analyze_spatial(p)
    assert ev.summary.accepted == 3
    assert all(a.selected_parent_device_id == "D01" and a.selected_row == "upper" for a in ev.associations)


def test_row_mid_body_is_ambiguous():
    p = perception(X1(upper=[("a", [120, 420, 180, 480])], rows=PRESENT))
    a = analyze_spatial(p).associations[0]
    assert a.status == S.AMBIGUOUS and R.ROW_MARGIN_TOO_SMALL in a.reasons and a.row_margin == 0
    assert a.best_row == "upper"


def test_provider_row_conflict():
    p = perception(X1(upper=[("a", [120, 610, 180, 670])], rows=PRESENT))
    a = analyze_spatial(p).associations[0]
    assert a.status == S.CONFLICTING and a.best_row == "lower" and R.PROVIDER_ROW_CONFLICT in a.reasons


def test_device_unassigned_ferrule_row_resolved_geometrically():
    p = perception(X1(unassigned=[("a", [120, 610, 180, 670])], rows=PRESENT))
    a = analyze_spatial(p).associations[0]
    assert a.location == "device.unassigned" and a.provider_row == "unassigned"
    assert a.status == S.PROVIDER_SUPPORTED and a.selected_row == "lower"


def test_ambiguous_device_boundary_blocks_acceptance_by_default():
    p = perception(X1(upper=[("a", [120, 230, 180, 290])], boundary="ambiguous"))
    a = analyze_spatial(p).associations[0]
    assert a.status == S.INSUFFICIENT_EVIDENCE and R.AMBIGUOUS_DEVICE_BOUNDARY in a.reasons
    cfg = SpatialConfig(decision={"accept_on_ambiguous_boundary": True})
    assert analyze_spatial(p, cfg).associations[0].status == S.PROVIDER_SUPPORTED


def test_cost_limit_and_corroboration():
    p = perception(X1(rows=PRESENT), unassigned=[fer("a", [212, 40, 262, 80])])
    a = analyze_spatial(p).associations[0]
    assert a.cost > SpatialConfig().decision.max_accept_cost
    assert a.status == S.INSUFFICIENT_EVIDENCE and R.COST_ABOVE_LIMIT in a.reasons


def test_deterministic_repeatability():
    p = three_terminal_groups()
    hashes = {analyze_spatial(p).content_sha256() for _ in range(5)}
    assert len(hashes) == 1


@pytest.mark.parametrize("scale, dx, dy", [(2, 37, 11), (3, 0, 0), (1, 250, 90)])
def test_scale_and_translation_invariance(scale, dx, dy):
    base = perception(X1(upper=[("a", [120, 230, 180, 290]), ("b", [165, 230, 225, 290])],
                         lower=[("c", [120, 610, 180, 670])]), X2(upper=[("d", [220, 230, 280, 290])]),
                      unassigned=[fer("e", [240, 640, 290, 700])])
    moved = transform_perception(base, scale, dx, dy, 1000 * scale + dx, 1000 * scale + dy)
    a, b = analyze_spatial(base), analyze_spatial(moved)
    for x, y in zip(a.associations, b.associations):
        assert (x.obs_id, x.status, x.selected_parent_device_id, x.selected_row, x.reasons) == (
            y.obs_id, y.status, y.selected_parent_device_id, y.selected_row, y.reasons)
        assert (x.cost is None) == (y.cost is None)
        if x.cost is not None:
            assert x.cost == pytest.approx(y.cost, abs=1e-5)
            assert x.relative.u == pytest.approx(y.relative.u, abs=1e-5)


def test_original_perception_is_not_mutated():
    p = perception(X1(upper=[("a", [520, 230, 580, 290])]), X2(rows=PRESENT),
                   unassigned=[fer("e", [220, 230, 280, 290])])
    before = json.dumps(p.model_dump(mode="json"), sort_keys=True)
    ev = analyze_spatial(p)
    assert json.dumps(p.model_dump(mode="json"), sort_keys=True) == before
    assert ev.source.inspection_id == p.inspection_id
    ids = {o.obs_id for o in p.observations() if o.kind == "ferrule"}
    assert {a.obs_id for a in ev.associations} == ids
    for a in ev.associations:
        obs = next(o for o in p.observations() if o.obs_id == a.obs_id)
        assert a.source_path == obs.provenance.source_path and a.ferrule_box_px == obs.box_px


def test_candidate_records_expose_components_and_rejections():
    ev = analyze_spatial(perception(X1(upper=[("a", [120, 230, 180, 290])]), X2(rows=PRESENT)))
    a = ev.associations[0]
    best = a.candidates[0]
    assert best.rank == 1 and best.components is not None
    total = sum(best.components.model_dump().values())
    assert best.cost == pytest.approx(total, abs=1e-5)
    rejected = [c for c in a.candidates if not c.passed_gates]
    assert rejected and all(c.rejection_reasons and c.cost is None for c in rejected)
