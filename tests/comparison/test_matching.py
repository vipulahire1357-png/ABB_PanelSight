import random

from comparison_engine.config import ComparisonConfig
from comparison_engine.matching import Element, align_row, row_scale

CFG = ComparisonConfig()


def row(labels, start=0.1, pitch=0.2, skip=(), shift=0.0):
    out = []
    for k, label in enumerate(labels):
        if k in skip:
            continue
        out.append(Element(f"E{k}", start + k * pitch + shift, -0.4, 0.1, 0.3, label))
    return out


def test_missing_middle_creates_one_gap_without_cascading_index_shift():
    exp = row("ABCD")
    obs = [Element(f"O{e.obs_id}", e.u, e.v, e.wn, e.hn, e.label) for e in exp if e.label != "B"]
    pitch, height, _ = row_scale(exp, [], CFG)
    ra = align_row(exp, obs, pitch, height, CFG)
    assert [(p.expected.label, p.observed.label) for p in ra.pairs] == [("A", "A"), ("C", "C"), ("D", "D")]
    assert [e.label for e in ra.unmatched_expected] == ["B"]
    assert ra.unmatched_observed == []


def test_extra_observation_is_left_unmatched():
    exp = [Element("E0", 0.1, 0, .1, .3), Element("E1", 0.3, 0, .1, .3), Element("E3", 0.7, 0, .1, .3)]
    obs = [Element("O0", 0.1, 0, .1, .3), Element("O1", 0.3, 0, .1, .3), Element("OX", 0.5, 0, .1, .3), Element("O3", 0.7, 0, .1, .3)]
    pitch, height, _ = row_scale(exp, [], CFG)
    ra = align_row(exp, obs, pitch, height, CFG)
    assert [o.obs_id for o in ra.unmatched_observed] == ["OX"]
    assert ra.unmatched_expected == []


def test_labels_are_not_part_of_the_correspondence_cost():
    exp = row("AB")
    obs = [Element("O0", exp[0].u, exp[0].v, .1, .3, "B"), Element("O1", exp[1].u, exp[1].v, .1, .3, "A")]
    pitch, height, _ = row_scale(exp, [], CFG)
    ra = align_row(exp, obs, pitch, height, CFG)
    assert [(p.expected.obs_id, p.observed.obs_id) for p in ra.pairs] == [("E0", "O0"), ("E1", "O1")]


def test_far_observation_is_gated_out():
    exp = row("A")
    obs = [Element("O0", exp[0].u + 0.2, exp[0].v, .1, .3)]
    ra = align_row(exp, obs, 0.2, 0.3, CFG)
    assert ra.pairs == [] and len(ra.unmatched_expected) == 1 and len(ra.unmatched_observed) == 1


def test_tie_breaking_is_deterministic_and_flagged_ambiguous():
    exp = [Element("E0", 0.40, 0, .1, .3), Element("E1", 0.50, 0, .1, .3)]
    obs = [Element("O0", 0.45, 0, .1, .3)]
    results = {tuple((p.expected.obs_id, p.observed.obs_id) for p in align_row(exp, obs, 0.2, 0.3, CFG).pairs) for _ in range(20)}
    assert len(results) == 1
    ra = align_row(exp, obs, 0.2, 0.3, CFG)
    assert ra.pairs[0].ambiguous


def test_input_order_does_not_change_correspondence():
    exp = row("ABCDE", skip=(2,))
    obs = [Element(f"O{k}", 0.1 + k * 0.2 + 0.01, -0.4, .1, .3) for k in range(5) if k != 3]
    base = align_row(exp, obs, 0.2, 0.3, CFG)
    rng = random.Random(3)
    for _ in range(10):
        e2, o2 = exp[:], obs[:]
        rng.shuffle(e2); rng.shuffle(o2)
        ra = align_row(e2, o2, 0.2, 0.3, CFG)
        assert [(p.expected.obs_id, p.observed.obs_id) for p in ra.pairs] == [(p.expected.obs_id, p.observed.obs_id) for p in base.pairs]


def test_row_scale_uses_minimum_gap_and_single_ferrule_fallback():
    exp = [Element("E0", 0.1, 0, .1, .3), Element("E1", 0.3, 0, .1, .3), Element("E2", 0.9, 0, .1, .3)]
    pitch, height, _ = row_scale(exp, [], CFG)
    assert abs(pitch - 0.2) < 1e-9 and abs(height - 0.3) < 1e-9
    pitch, _, how = row_scale(exp[:1], [], CFG)
    assert abs(pitch - 0.15) < 1e-9 and "single" in how
