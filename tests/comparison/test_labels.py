from comparison_engine.config import ComparisonConfig
from comparison_engine.labels import compare_device_names, labels_equal, ocr_confusable

CFG = ComparisonConfig()


def test_identifiers_require_exact_equality():
    assert labels_equal("-BAR1-11", "-BAR1-11")
    assert not labels_equal("-BAR1-11", "-BAR1-17")
    assert not labels_equal("X01", "X1")
    assert not labels_equal("A-1", "A1")
    assert not labels_equal("a1", "A1")
    assert labels_equal(" A1 ", "A1")
    assert not labels_equal(None, None)


def test_ocr_confusables_are_detected_but_not_accepted():
    pairs = CFG.ocr_confusable_pairs
    assert ocr_confusable("-BAR1-L1", "-BARI-L1", pairs)
    assert ocr_confusable("O10", "010", pairs)
    assert ocr_confusable("S5", "55", pairs)
    assert ocr_confusable("B8", "88", pairs)
    assert not ocr_confusable("-BAR1-11", "-BAR1-17", pairs)
    assert not ocr_confusable("ABC", "ABCD", pairs)
    assert not labels_equal("-BAR1-L1", "-BARI-L1")


def test_device_name_aliases_are_explicit_and_conservative():
    assert compare_device_names("VMR", "vmr", CFG)[0] == "match"
    assert compare_device_names("VMR", "Voltage Monitoring Relay", CFG)[0] == "possible_equivalent"
    aliased = ComparisonConfig(device_aliases={"VMR": ["Voltage Monitoring Relay"]})
    assert compare_device_names("VMR", "Voltage  monitoring relay", aliased)[0] == "match"
    assert compare_device_names("VMR", "MCCB", CFG)[0] == "mismatch"
    assert compare_device_names("VMR", None, CFG)[0] == "unavailable"


def test_conflicting_alias_configuration_is_rejected():
    import pytest
    with pytest.raises(ValueError):
        ComparisonConfig(device_aliases={"VMR": ["Relay"], "MCB": ["relay"]})
