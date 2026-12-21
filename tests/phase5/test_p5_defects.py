"""Defect detection, sequence alignment and finding de-duplication."""
import random
from dataclasses import replace

import pytest

from hierarchical_comparison import Verdict
from hierarchical_comparison.sequence import align

from .helpers import diagnostic_codes as codes, fuses, mcb, row, run, tb, two, v5


def test_practical_example_swap_and_suspected_missing():
    ref = two()
    insp = [tb(100, 200, "X1", ["-X1-2", "-X1-1"], ["-X1-3", "-X1-4"]),
            tb(200, 300, "X2", ["-X2-1", "-X2-2"], ["-X2-3", "-X2-4"], skip_up=(1,))]
    r = run(v5(ref, insp, tag="example"))
    assert r.status == Verdict.FAIL
    assert codes(r, "defect") == ["SWAPPED_FERRULES"] and codes(r, "incomplete") == ["SUSPECTED_MISSING_FERRULE"]
    assert row(r, "REF-D01", "lower").status == "MATCH" and row(r, "REF-D02", "upper").status == "INCOMPLETE"


def test_deletion_does_not_shift_identities():
    ref = [tb(100, 400, "X1", ["A", "B", "C", "D"])]
    r = run(v5(ref, [tb(100, 400, "X1", ["A", "B", "C", "D"], skip_up=(1,))], tag="del"))
    assert codes(r) == ["SUSPECTED_MISSING_FERRULE"]
    assert r.findings[0].expected_value == "B" and "WRONG_FERRULE_ID" not in codes(r)
    up = row(r, "REF-D01", "upper")
    assert [f.status for f in up.ferrules] == ["MATCH", "SUSPECTED_MISSING_FERRULE", "MATCH", "MATCH"]


def test_substitution_is_wrong_id_at_matched_position():
    ref = [tb(100, 400, "X1", ["A", "B", "C"])]
    r = run(v5(ref, [tb(100, 400, "X1", ["A", "Z", "C"])], tag="sub"))
    assert codes(r) == ["WRONG_FERRULE_ID"]
    f = r.findings[0]
    assert (f.expected_value, f.observed_value, f.slot_ids) == ("B", "Z", ["REF-D01-WU02"])


def test_swap_reported_once_without_wrong_id_or_missing():
    ref = [tb(100, 400, "X1", ["A", "B", "C"])]
    r = run(v5(ref, [tb(100, 400, "X1", ["A", "C", "B"])], tag="swap"))
    assert codes(r) == ["SWAPPED_FERRULES"]


def test_swap_with_unreliable_position_is_not_confirmed():
    ref = [tb(100, 400, "X1", ["A", "B", "C"])]
    insp = tb(100, 400, "X1", ["A", "C", "B"])
    moved = list(insp.upper)
    a, b, c, e = moved[1].box
    moved[1] = replace(moved[1], box=(a + 45, b, c + 45, e))       # tol_u = 40 px, midpoint 50 px
    r = run(v5(ref, [replace(insp, upper=tuple(moved))], tag="swapunrel"))
    assert "SWAPPED_FERRULES" not in codes(r) and r.status == Verdict.INCOMPLETE


def test_sleeve_displacement_to_empty_neighbour_confirms_position_only():
    ref = [tb(100, 400, "X1", ["A", "B", "C", None])]
    insp = [tb(100, 400, "X1", ["A", "B", None, "C"])]
    r = run(v5(ref, insp, tag="reloc"))
    assert codes(r) == ["WRONG_TERMINAL_POSITION"] and r.status == Verdict.FAIL
    finding = r.findings[0]
    assert finding.reason_code == "position_beyond_tolerance"
    assert finding.supporting_evidence["position_basis"] == "approved_observed_position"
    assert finding.supporting_evidence["connection_verified"] is False


def test_ferrule_on_wrong_row_and_wrong_device():
    ref = two()
    wrong_row = [tb(100, 200, "X1", ["-X1-1", None], ["-X1-3", "-X1-4", "-X1-2"][:2] + [] if False else ["-X1-3", "-X1-2"]), two()[1]]
    r = run(v5(ref, wrong_row, tag="wrongrow"))
    assert "WRONG_TERMINAL_POSITION" in codes(r, "defect")
    wrong_dev = [tb(100, 200, "X1", ["-X1-1", "-X2-2"], ["-X1-3", "-X1-4"]), tb(200, 300, "X2", ["-X2-1", None], ["-X2-3", "-X2-4"])]
    r2 = run(v5(ref, wrong_dev, tag="wrongdev"))
    assert "WRONG_TERMINAL_POSITION" in codes(r2, "defect") and "WRONG_FERRULE_ID" not in codes(r2)


def test_extra_ferrule_confirmed_at_unapproved_distinct_position():
    ref = [tb(100, 400, "X1", ["A", "B", None])]
    r = run(v5(ref, [tb(100, 400, "X1", ["A", "B", "C"])], tag="extra"))
    assert codes(r) == ["EXTRA_FERRULE"]


def test_extra_ferrule_in_approved_empty_row():
    ref = [tb(100, 400, "X1", ["A", "B"])]
    r = run(v5(ref, [tb(100, 400, "X1", ["A", "B"], ["Q"])], tag="extraempty"))
    assert codes(r, "defect") == ["EXTRA_FERRULE"]


def test_wrong_missing_and_swapped_device_labels():
    ref = two()
    r = run(v5(ref, [replace(ref[0], label="X7"), ref[1]], tag="lblwrong"))
    assert codes(r) == ["WRONG_DEVICE_ID"]
    r = run(v5(ref, [replace(ref[0], label=None, label_state="absent"), ref[1]], tag="lblmiss"))
    assert codes(r) == ["MISSING_DEVICE_LABEL"]
    r = run(v5(ref, [replace(ref[0], label="X2"), replace(ref[1], label="X1")], tag="lblswap"))
    assert codes(r) == ["WRONG_DEVICE_ID"]


def test_missing_device_suspected_and_extra_device_confirmed():
    r = run(v5(fuses(texts=("F1", "F2", "F3")), fuses(texts=("F1", "F2")), tag="missdev"))
    assert codes(r) == ["COMPARISON_INCONCLUSIVE"] and r.status == Verdict.INCOMPLETE
    assert r.findings[0].reason_code == "required_device_not_observed"
    r2 = run(v5(fuses(texts=("F1", "F2")), fuses(texts=("F1", "F2", "F3")), tag="extradev"))
    assert codes(r2) == ["EXTRA_DEVICE"] and r2.status == Verdict.FAIL


def test_wrong_device_type_and_ambiguous_correspondence():
    r = run(v5([mcb()], [replace(mcb(), device_type="fuse")], tag="type"))
    assert r.status == Verdict.PASS and not codes(r, "defect")
    assert "AMBIGUOUS_DEVICE_TYPE" in {d.code for d in r.diagnostics}
    r2 = run(v5(fuses(texts=("F1",)), fuses(texts=("F1", "F1")), tag="ambig"))
    assert r2.status == Verdict.INCOMPLETE and not codes(r2, "defect")


def test_unreadable_and_occluded_ferrules_are_review():
    ref = two()
    bad = two()
    f = bad[0].upper[1]
    bad[0] = replace(bad[0], upper=(bad[0].upper[0], replace(f, text=None, status="unreadable")))
    r = run(v5(ref, bad, tag="unread"))
    assert r.status == Verdict.INCOMPLETE and codes(r) == ["UNREADABLE_FERRULE_ID"]
    bad[0] = replace(bad[0], upper=(bad[0].upper[0], replace(f, text=None, status="occluded")))
    r = run(v5(ref, bad, tag="occl"))
    assert codes(r) == ["OCCLUSION"]
    fixed = two()
    fixed[0] = replace(fixed[0], upper=(fixed[0].upper[0], replace(f, text=None, status="unreadable", corrected_text="-X1-2")))
    r = run(v5(ref, fixed, tag="unreadfix"))
    assert r.status == Verdict.PASS and row(r, "REF-D01", "upper").ferrules[1].text_source == "human_correction"


def test_partial_device_with_complete_local_evidence_matches():
    ref = two()
    r = run(v5(ref, [ref[0], replace(ref[1], partial=True, fraction=0.5)], tag="partial"))
    assert r.status == Verdict.PASS and not codes(r, "defect")


def test_multi_capacity_stacked_terminal():
    from hierarchical_comparison.synthetic import DeviceSpec, FerruleSpec

    def stacked(texts):
        up = tuple(FerruleSpec(t, (110, y0, 190, y0 + 28)) for t, y0 in zip(texts, (232, 262)) if t)
        return DeviceSpec("terminal_block", (100, 300, 200, 600), "X1", upper=up, upper_positions=1, lower_positions=0)
    assert run(v5([stacked(["P", "Q"])], [stacked(["Q", "P"])], tag="cap")).status == Verdict.PASS
    r = run(v5([stacked(["P", "Q"])], [stacked(["P", None])], tag="capm"))
    assert codes(r) == ["SUSPECTED_MISSING_FERRULE"] and r.findings[0].expected_value == "Q"


# ---------------------------------------------------------------- randomized sequence regression
@pytest.mark.parametrize("seed", range(40))
def test_random_single_edit_is_classified_at_its_position(seed):
    rng = random.Random(seed)
    n = rng.randint(3, 6)
    texts = [f"-K{seed}-{i}" for i in range(1, n + 1)]
    ref = [tb(100, 100 + 60 * n, "K", texts)]
    op = rng.choice(["delete", "substitute", "swap", "none"])
    obs, k = list(texts), rng.randrange(n)
    if op == "delete":
        obs[k] = None
    elif op == "substitute":
        obs[k] = "-ZZ-9"
    elif op == "swap":
        k = min(k, n - 2)
        obs[k], obs[k + 1] = obs[k + 1], obs[k]
    insp = [tb(100, 100 + 60 * n, "K", obs)]
    r = run(v5(ref, insp, tag=f"rand{seed}"))
    expected = {"delete": ["SUSPECTED_MISSING_FERRULE"], "substitute": ["WRONG_FERRULE_ID"],
                "swap": ["SWAPPED_FERRULES"], "none": []}[op]
    assert codes(r) == expected, (op, k, codes(r))
    if op != "none":
        assert r.findings[0].slot_ids[0] == f"REF-D01-WU{k + 1:02d}"


def test_alignment_unit_cases():
    tol = [0.05] * 4
    pairs = align([0.1, 0.3, 0.5, 0.7], tol, [0.1, 0.5, 0.7], gate=2.5)
    assert [(p.expected, p.observed) for p in pairs] == [(0, 0), (1, None), (2, 1), (3, 2)]
    pairs = align([0.1, 0.3], tol[:2], [0.1, 0.2, 0.3], gate=2.5)
    assert [(p.expected, p.observed) for p in pairs] == [(0, 0), (None, 1), (1, 2)]
