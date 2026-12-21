from concurrent.futures import ThreadPoolExecutor

from hierarchical_comparison.benchmark import GroundTruth, Outcome, evaluate, perception_metrics, run_synthetic_suite
from hierarchical_comparison.synthetic import build_perception, terminal_group

from .helpers import run, two, v5


def test_synthetic_suite_regression_gates():
    report = run_synthetic_suite()
    p5 = report["variants"]["phase5_signature"]
    assert p5["false_pass_rate"] == 0.0 and p5["false_fail_rate"] == 0.0 and p5["error_rate"] == 0.0
    assert p5["unnecessary_incomplete_rate"] <= report["variants"]["phase4_admin_terminals"]["unnecessary_incomplete_rate"]
    assert p5["ai_calls_per_image"] == 1.0


def test_evaluate_definitions():
    good = GroundTruth("g", ["mcb"], "PASS")
    bad = GroundTruth("b", ["mcb"], "FAIL", ["WRONG_FERRULE_ID"], category="ferrule")
    m = evaluate([Outcome(good, "PASS", [], [], 1.0), Outcome(good, "INCOMPLETE", [], ["X"], 2.0),
                  Outcome(bad, "PASS", [], [], 1.0), Outcome(bad, "FAIL", ["WRONG_FERRULE_ID"], [], 1.0)])
    assert m["false_pass_rate"] == 0.5 and m["unnecessary_incomplete_rate"] == 0.5 and m["false_fail_rate"] == 0.0
    assert m["defects"]["WRONG_FERRULE_ID"]["recall"] == 0.5 and m["defects"]["WRONG_FERRULE_ID"]["precision"] == 1.0
    assert evaluate([])["false_pass_rate"] is None


def test_perception_metrics_against_ground_truth():
    dev = [terminal_group(100, 200, "X1", ["-X1-1", "-X1-2"])]
    p = build_perception(dev, width=1000, height=1000, inspection_id="i", image_sha="0" * 64)
    truth = {"devices": [{"id": "T1", "type": "terminal_block", "box_px": [100, 300, 200, 600], "label": "X1",
                          "ferrules": [{"box_px": f.box, "text": f.text, "row": "upper"} for f in dev[0].upper]}]}
    m = perception_metrics(p, truth)
    assert m["device_precision"] == m["device_recall"] == 1.0 and m["ferrule_ocr_exact"] == 1.0
    assert m["association_accuracy"] == 1.0


def test_concurrent_repeated_comparisons_are_identical():
    case = v5(two(), two(), tag="conc")
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: run(case), range(12)))
    assert len({r.fingerprint for r in results}) == 1
    assert len({str(r.substantive_dict()) for r in results}) == 1
