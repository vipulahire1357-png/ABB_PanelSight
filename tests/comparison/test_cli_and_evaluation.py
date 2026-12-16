import json

from comparison_engine.cli import main
from comparison_engine.evaluation import evaluate, standard_scenarios
from comparison_engine import synthetic as syn
from tests.comparison.helpers import variant


def write(tmp_path, case, prefix):
    names = [f"{prefix}_ref.json", f"{prefix}_insp.json", f"{prefix}_ref.png", f"{prefix}_insp.png"]
    for name, data in zip(names, case.args()):
        (tmp_path / name).write_bytes(data)
    return [str(tmp_path / n) for n in names]


def run(paths, *extra):
    return main(["compare", "--reference", paths[0], "--inspection", paths[1], "--reference-image", paths[2],
                 "--inspection-image", paths[3], *extra])


def test_cli_exit_codes_distinguish_pass_fail_review_error(tmp_path, capsys):
    assert run(write(tmp_path, syn.make_case(), "p")) == 0
    assert run(write(tmp_path, syn.make_case(insp_spec=variant(lambda s: s.upper.__setitem__(0, "-Z"))), "f")) == 5
    unread = lambda p: p["upper"][0].update(text=None, status="unreadable")
    assert run(write(tmp_path, syn.make_case(insp_edit=unread, insp_original_edit=unread), "r")) == 3
    paths = write(tmp_path, syn.make_case(), "e")
    paths[3] = str(tmp_path / "missing.png")
    assert run(paths) == 4


def test_cli_writes_output_visualization_and_refuses_overwrite(tmp_path):
    paths = write(tmp_path, syn.make_case(insp_spec=variant(lambda s: s.upper.__setitem__(1, "-ZZ"))), "v")
    out, vis = tmp_path / "out" / "comparison.json", tmp_path / "vis.png"
    assert run(paths, "--output", str(out), "--visualize", str(vis)) == 5
    data = json.loads(out.read_text())
    assert data["schema_version"] == "panelsight.comparison.v1" and data["status"] == "FAIL"
    assert vis.is_file()
    assert run(paths, "--output", str(out)) == 2
    cfg = tmp_path / "cfg.json"; cfg.write_text('{"unknown_threshold": 1}')
    assert run(paths, "--config", str(cfg)) == 2


def test_evaluation_metrics_on_synthetic_scenarios():
    report = evaluate(standard_scenarios(per_kind=2, seed=7))
    assert report["scenarios"] == 18
    assert report["false_pass_rate"] == 0.0
    assert report["data"].startswith("synthetic")
    assert set(report["latency_ms"]) == {"mean", "median", "p95", "max"}
