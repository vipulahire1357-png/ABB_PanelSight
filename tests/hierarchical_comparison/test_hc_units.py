import math

import pytest

from hierarchical_comparison.alignment import DeviceGeom, Similarity, estimate_alignment
from hierarchical_comparison.assignment import assign
from hierarchical_comparison.config import HierarchicalComparisonConfig, load_config
from hierarchical_comparison.exceptions import ConfigurationError
from hierarchical_comparison.schemas import Finding
from hierarchical_comparison.text import compare, normalize


def test_assignment_is_optimal_and_respects_infeasible_pairs():
    cost = [[0.1, 0.9, None], [0.8, 0.2, 0.3], [None, 0.25, 0.05]]
    assert assign(cost, 1.0) == [(0, 0), (1, 1), (2, 2)]
    assert assign([[None, None]], 1.0) == []
    assert assign([[5.0]], 1.0) == []  # cheaper to leave both unmatched


def test_assignment_rectangular_and_deterministic():
    cost = [[0.1, 0.1], [0.1, 0.1], [0.1, 0.1]]
    assert assign(cost, 1.0) == assign(cost, 1.0)
    assert len(assign(cost, 1.0)) == 2


def test_text_normalization_and_confusables():
    assert normalize(" -x1\u20131 ") == "-X1-1"
    assert compare("-X1-1", "-x1-1") == "match"
    assert compare("-X1-0", "-X1-O") == "confusable"
    assert compare("-X1-1", "-X2-1") == "mismatch"
    assert compare(None, "-X1-1") == "unavailable"


def _g(i, x, t="fuse", label=None):
    return DeviceGeom(f"D{i}", t, (x, 300.0, x + 60.0, 600.0), label_text=label, label_reliable=label is not None)


def test_alignment_recovers_similarity():
    ref = [_g(i, 100 + 60 * i) for i in range(4)]
    sim = Similarity(1.5, math.radians(3), 20, -10)
    insp = []
    for g in ref:
        cx, cy = sim.point(g.cx, g.cy)
        insp.append(DeviceGeom(g.obs_id, "fuse", (cx - 45, cy - 225, cx + 45, cy + 225)))
    est, res = estimate_alignment(ref, insp, HierarchicalComparisonConfig().alignment)
    assert res.reliable and res.inliers == 4
    assert abs(est.scale - 1.5) < 1e-6 and abs(res.rotation_deg - 3) < 1e-3


def test_periodic_tie_is_ambiguous_without_label_votes():
    ref = [_g(i, 100 + 60 * i) for i in range(3)]
    insp = [_g(i, 100 + 60 * i) for i in range(2)]  # which two of three? geometric tie
    _, res = estimate_alignment(ref, insp, HierarchicalComparisonConfig().alignment)
    assert not res.reliable and "ambiguous_geometric_hypotheses" in res.reasons


def test_periodic_tie_resolved_only_by_decisive_label_agreement():
    ref = [_g(i, 100 + 60 * i, label=f"F{i}") for i in range(3)]
    insp = [_g(10 + i, 160 + 60 * i, label=f"F{i + 1}") for i in range(2)]
    _, res = estimate_alignment(ref, insp, HierarchicalComparisonConfig().alignment)
    assert res.reliable and res.method == "similarity_ocr_tiebreak"


def test_config_validation_and_digest():
    cfg = load_config()
    assert cfg.sha256() == load_config(cfg.model_dump(mode="json") | {}).sha256()
    with pytest.raises(ConfigurationError):
        load_config({"config_version": "other"})
    with pytest.raises(ConfigurationError):
        load_config({"correspondence": {"accept_cost": 5.0, "unmatched_cost": 1.0}})


def test_finding_contract_rejects_unconfirmed_defects():
    with pytest.raises(ValueError):
        Finding(finding_id="x", code="MISSING_FERRULE", category="defect", evidence="suspected", reason_code="r", message="m")
    with pytest.raises(ValueError):
        Finding(finding_id="x", code="SUSPECTED_MISSING_FERRULE", category="defect", evidence="confirmed",
                reason_code="r", message="m")


def test_routing_detects_hierarchical_evidence():
    from hierarchical_comparison import is_hierarchical_evidence
    assert is_hierarchical_evidence({"metadata_schema_version": "panelsight.golden_reference.v2"}, {})
    assert is_hierarchical_evidence({}, {"perception": {"schema_version": "panelsight.perception.v2"}})
    assert not is_hierarchical_evidence({"metadata_schema_version": "panelsight.golden_reference.v1",
                                         "perception": {"schema_version": "panelsight.perception.v1"}}, {})
    assert not is_hierarchical_evidence(b"{bad", {})
