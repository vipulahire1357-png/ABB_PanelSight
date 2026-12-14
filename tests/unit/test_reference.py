import json

import pytest

from panelsight.domain.reference import GoldenReference, ReferenceError_, load_reference


def test_example_is_demo_unapproved(ref):
    assert ref.is_demo and not ref.is_approved
    assert "NOT AN APPROVED" in ref.title
    lower = ref.row_for("lower_terminal_row")
    assert all(p.terminal_id is None for p in lower.positions)  # no invented terminal identities


def test_production_rejects_unapproved(tmp_path, ref_dict):
    p = tmp_path / "r.json"
    p.write_text(json.dumps(ref_dict))
    with pytest.raises(ReferenceError_, match="unapproved"):
        load_reference(p, "production")


def test_approved_requires_metadata(ref_dict):
    ref_dict["approval"] = {"status": "approved"}
    with pytest.raises(Exception, match="approved_by"):
        GoldenReference.model_validate(ref_dict)


def test_terminal_assignment_requires_ids(ref_dict):
    ref_dict["rows"][1]["required_checks"].append("terminal_assignment")
    with pytest.raises(Exception, match="terminal_identity_basis"):
        GoldenReference.model_validate(ref_dict)


def test_duplicates_and_gaps_rejected(ref_dict):
    d = json.loads(json.dumps(ref_dict))
    d["rows"][0]["positions"][1]["expected_ferrule"] = "-BAR1-L1"
    with pytest.raises(Exception, match="duplicate"):
        GoldenReference.model_validate(d)
    d = json.loads(json.dumps(ref_dict))
    d["rows"][0]["positions"][2]["position"] = 7
    with pytest.raises(Exception, match="gaps"):
        GoldenReference.model_validate(d)
    d = json.loads(json.dumps(ref_dict))
    d["unexpected"] = 1
    with pytest.raises(Exception):
        GoldenReference.model_validate(d)


def test_invalid_file(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text("{not json")
    with pytest.raises(ReferenceError_):
        load_reference(p)
    with pytest.raises(ReferenceError_, match="not found"):
        load_reference(tmp_path / "missing.json")


def test_normalization_is_explicit_and_never_substitutes_characters(ref):
    assert ref.normalize(" -BAR1\u2013L1 ") == "-BAR1-L1"
    assert ref.normalize("-BARI-L1") != ref.normalize("-BAR1-L1")      # I vs 1 not corrected
    assert ref.normalize("-BAR1-LO") != ref.normalize("-BAR1-L0")      # O vs 0 not corrected
    assert ref.normalize("-bar1-l1") != "-BAR1-L1"                     # case sensitive by reference


def test_hash_changes_with_revision(ref_dict):
    a = GoldenReference.model_validate(ref_dict).content_hash()
    ref_dict["revision"] = "2"
    assert GoldenReference.model_validate(ref_dict).content_hash() != a


def test_structural_context_has_no_expected_labels(ref):
    ctx = ref.structural_context()
    for r in ref.rows:
        for p in r.positions:
            assert p.expected_ferrule not in ctx
