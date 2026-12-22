"""Positive-match-first behaviour: clean crops PASS without verified terminal geometry,
and PASS is never produced when a required condition is unresolved."""
from dataclasses import replace

from hierarchical_comparison import Verdict
from hierarchical_comparison.synthetic import build_case, jitter_devices, transform_devices

from .helpers import diagnostic_codes as codes, fuses, mcb, row, run, tb, two, v5


def test_clean_single_mcb_passes_on_positive_path():
    r = run(v5([mcb()], [mcb()], tag="mcb"))
    assert r.status == Verdict.PASS, r.status_reason
    assert r.schema_version == "panelsight.hierarchical_comparison.v4"
    up = row(r, "REF-D01", "upper")
    assert up.path == "positive" and up.expected_count == up.observed_count == 3
    assert up.expected_sequence == up.observed_sequence == ["-FCM10-1", "-FCM10-3", "-FCM10-5"]
    assert all(f.status == "MATCH" and f.within_tolerance and f.match_reasons for f in up.ferrules)
    assert r.metrics.additional_ai_requests == 0


def test_clean_multi_device_terminal_blocks_pass_without_admin_terminals():
    ref = two()
    r = run(v5(ref, ref, tag="tb2"))
    assert r.status == Verdict.PASS and r.wiring_summary.rows_match == 4 and r.wiring_summary.rows_positive_path == 4
    assert not r.findings


def test_phase4_matches_clean_crop_with_provisional_slots():
    ref = two()
    r4 = run(build_case(ref, ref, admin=False, tag="tb2-p4"))
    assert r4.status == Verdict.PASS and not codes(r4)


def test_five_identical_fuse_holders_pass():
    r = run(v5(fuses(), fuses(), tag="f5"))
    assert r.status == Verdict.PASS and r.summary.matched_devices == 5


def test_normal_sleeve_movement_is_tolerated():
    ref = two()
    for seed in range(12):
        r = run(v5(ref, jitter_devices(ref, seed, du_px=3, dv_px=5), tag=f"jit{seed}"))
        assert r.status == Verdict.PASS, (seed, r.status_reason)


def test_systematic_device_box_bias_is_removed_by_row_offset():
    ref = [tb(100, 400, "X1", ["A", "B", "C", "D"])]
    shifted = [replace(ref[0], upper=tuple(replace(f, box=(f.box[0] + 7, f.box[1], f.box[2] + 7, f.box[3])) for f in ref[0].upper))]
    r = run(v5(ref, shifted, tag="bias"))
    assert r.status == Verdict.PASS, r.status_reason
    from hierarchical_comparison.sequence import align_with_offset
    pairs, delta = align_with_offset([0.1, 0.3, 0.5], [0.02] * 3, [0.125, 0.325, 0.525], gate=2.5, max_offset=0.03)
    assert abs(delta - 0.025) < 1e-9 and [(p.expected, p.observed) for p in pairs] == [(0, 0), (1, 1), (2, 2)]
    pairs, delta = align_with_offset([0.1, 0.3, 0.5], [0.02] * 3, [0.16, 0.36, 0.56], gate=2.5, max_offset=0.03)
    assert delta == 0.0  # a shift larger than the bound is never absorbed


def test_translation_scale_rotation_and_crop_size():
    ref = two()
    insp = transform_devices(ref, scale=1.25, dx=60, dy=-40, angle_deg=3.0, centre=(500, 500))
    r = run(v5(ref, insp, tag="rot", insp_size=(1300, 1200), inspection_orientations={"D01": 3.0, "D02": 3.0}))
    assert r.status == Verdict.PASS, r.status_reason
    r2 = run(v5(fuses(), transform_devices(fuses(), dx=-80, dy=50), tag="trans", insp_size=(700, 900)))
    assert r2.status == Verdict.PASS


def test_rotation_without_orientation_is_not_pass():
    ref = two()
    r = run(v5(ref, transform_devices(ref, angle_deg=6.0, centre=(500, 500)), tag="rotno"))
    assert r.status != Verdict.PASS


def test_empty_rows_match_only_when_visible_and_empty():
    ref = [tb(100, 400, "X1", ["A", "B", "C"])]
    assert run(v5(ref, ref, tag="empty")).status == Verdict.PASS
    hidden = [replace(ref[0], rows=("present", "not_visible"))]
    r = run(v5(ref, hidden, tag="emptyhidden"))
    assert r.status == Verdict.INCOMPLETE and "COMPARISON_INCONCLUSIVE" in codes(r)
    assert "INCOMPLETE_INSPECTION_COVERAGE" in {d.code for d in r.diagnostics}
    assert row(r, "REF-D01", "lower").status == "INCOMPLETE"


def test_unobserved_row_never_passes_because_both_arrays_are_empty():
    ref = [tb(100, 400, "X1", ["A", "B"])]
    unseen = [replace(tb(100, 400, "X1", ["A", "B"], skip_up=(0, 1)), rows=("not_visible", "empty"))]
    r = run(v5(ref, unseen, tag="unseen"))
    assert r.status == Verdict.INCOMPLETE and not codes(r, "defect")


def test_quality_estimates_do_not_override_complete_positive_evidence():
    ref = two()
    mild = {"blur_score": 45.0, "warnings": ["blur_below_threshold"]}
    r = run(v5(ref, ref, tag="mild", inspection_quality=mild))
    assert r.status == Verdict.PASS and [d.code for d in r.diagnostics].count("IMAGE_QUALITY_NOTE") == 1
    severe = {"blur_score": 5.0, "warnings": ["blur_below_threshold"]}
    r2 = run(v5(ref, ref, tag="severe", inspection_quality=severe))
    assert r2.status == Verdict.INCOMPLETE and not codes(r2, "defect")
    assert any(f.reason_code == "image_recapture_required" for f in r2.findings)


def test_repeated_ferrule_ids_are_separate_observations():
    ref = [tb(100, 400, "X1", ["-X1-1", "-X1-1", "-X1-2"])]
    r = run(v5(ref, ref, tag="rep"))
    assert r.status == Verdict.PASS
    assert row(r, "REF-D01", "upper").expected_sequence == ["-X1-1", "-X1-1", "-X1-2"]


def test_boundary_zone_ownership_resolved_by_approved_signature():
    from hierarchical_comparison.synthetic import DeviceSpec, ferrules
    names = lambda p: [f"-{p}-{i}" for i in range(1, 7)]

    def tg(x0, x1, label, texts):
        return DeviceSpec("terminal_block", (x0, 300, x1, 600), label, upper=ferrules(x0, x1, 6, 230, 290, texts, margin=2),
                          upper_positions=6, lower_positions=0)
    ref = [tg(100, 200, "X1", names("X1")), tg(200, 300, "X2", names("X2"))]
    own = [{"obs_id": "D01-U06", "device_obs_id": "D01", "row": "upper"},
           {"obs_id": "D02-U01", "device_obs_id": "D02", "row": "upper"}]
    r = run(v5(ref, ref, tag="bz", ownership=own))
    assert r.status == Verdict.PASS, r.status_reason
    bases = {f.association_basis for d in r.wiring for f in d.upper.ferrules}
    assert bases == {"phase2_accepted", "signature_constrained"}
