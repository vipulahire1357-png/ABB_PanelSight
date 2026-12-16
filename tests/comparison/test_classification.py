from dataclasses import dataclass

from comparison_engine.classification import aggregate, find_relocations
from comparison_engine.schemas import ComparisonStatus


@dataclass
class W:
    key: tuple
    observed_label: str


def test_swap_cycle_and_permutation():
    index = {"A": [("upper", 1)], "B": [("upper", 2)], "C": [("upper", 3)]}
    status = {("upper", 1): "WRONG_FERRULE_ID", ("upper", 2): "WRONG_FERRULE_ID", ("upper", 3): "WRONG_FERRULE_ID"}
    cycles, notes = find_relocations([W(("upper", 1), "B"), W(("upper", 2), "A")], index, status)
    assert cycles == [[("upper", 1), ("upper", 2)]] and not notes
    cycles, _ = find_relocations([W(("upper", 1), "B"), W(("upper", 2), "C"), W(("upper", 3), "A")], index, status)
    assert len(cycles) == 1 and len(cycles[0]) == 3


def test_repeated_labels_never_assert_specific_swap():
    index = {"A": [("upper", 1), ("upper", 2)], "B": [("upper", 3)]}
    status = {("upper", 1): "MATCH", ("upper", 2): "WRONG_FERRULE_ID", ("upper", 3): "WRONG_FERRULE_ID"}
    cycles, notes = find_relocations([W(("upper", 2), "B"), W(("upper", 3), "A")], index, status)
    assert cycles == []
    assert notes[("upper", 3)]["relation"] == "label_expected_at_multiple_positions"
    assert notes[("upper", 2)]["relation"] == "label_belongs_to_other_position"


def test_unknown_label_stays_wrong_id():
    cycles, notes = find_relocations([W(("lower", 1), "Z")], {"A": [("lower", 1)]}, {("lower", 1): "WRONG_FERRULE_ID"})
    assert cycles == [] and notes[("lower", 1)]["relation"] == "label_not_expected_anywhere"


def test_status_priority():
    assert aggregate(1, 5, 5) == ComparisonStatus.ERROR
    assert aggregate(0, 1, 5) == ComparisonStatus.FAIL
    assert aggregate(0, 0, 1) == ComparisonStatus.REVIEW
    assert aggregate(0, 0, 0) == ComparisonStatus.PASS
