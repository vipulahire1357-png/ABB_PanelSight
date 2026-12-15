import json

import pytest

from inspection_engine import cli
from inspection_engine.engine import InspectionEngine

from .conftest import FakeClient, synthetic_response


def test_check_config_without_key(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ABBY_API_KEY", raising=False)
    assert cli.main(["check-config"]) == cli.EXIT_USAGE
    assert "ABBY_API_KEY is not set" in capsys.readouterr().out


def test_check_config_with_key_hides_it(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("ABBY_API_KEY=cli-secret-key-987654\n")
    monkeypatch.delenv("ABBY_API_KEY", raising=False)
    assert cli.main(["check-config"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "cli-secret-key-987654" not in out and "set (hidden)" in out


def test_inspect_missing_key_exit_code(tmp_path, monkeypatch, synthetic_png):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ABBY_API_KEY", raising=False)
    assert cli.main(["inspect", "--image", str(synthetic_png)]) == cli.EXIT_USAGE


def test_inspect_and_batch_with_fake_client(tmp_path, monkeypatch, synthetic_png, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("ABBY_API_KEY=cli-secret-key-987654\n")
    monkeypatch.delenv("ABBY_API_KEY", raising=False)
    monkeypatch.setattr(cli, "_engine", lambda s: InspectionEngine(s, client=FakeClient(primary=synthetic_response())))
    assert cli.main(["inspect", "--image", str(synthetic_png), "--output", str(tmp_path / "out")]) == cli.EXIT_OK
    assert "COMPLETE" in capsys.readouterr().out
    folder = tmp_path / "imgs"
    folder.mkdir()
    for i in range(3):
        (folder / f"d{i}.png").write_bytes(synthetic_png.read_bytes())
    (folder / "notes.txt").write_text("ignore")
    assert cli.main(["batch", "--input", str(folder), "--output", str(tmp_path / "out")]) == cli.EXIT_OK
    summaries = list((tmp_path / "out").rglob("batch_summary.json"))
    summary = json.loads(summaries[0].read_text())
    assert summary["total_images"] == 3 and summary["completed"] == 3
    assert summary["average_api_requests_per_image"] == 1
    # regenerate annotation without AI
    meta = next((tmp_path / "out").rglob("d0/metadata.json"))
    assert cli.main(["annotate", "--image", str(folder / "d0.png"), "--metadata", str(meta)]) == cli.EXIT_OK
    assert (meta.parent / "annotated_regenerated_1.jpg").exists()
    # evaluation with ground truth
    gt_dir = tmp_path / "gt"
    gt_dir.mkdir()
    (gt_dir / "d0.json").write_text(json.dumps({"image": "d0.png", "device": None, "upper": [], "lower": []}))
    assert cli.main(["evaluate", "--ground-truth", str(gt_dir), "--predictions", str(tmp_path / "out")]) == cli.EXIT_OK


def test_batch_empty_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ABBY_API_KEY", "cli-secret-key-987654")
    (tmp_path / "empty").mkdir()
    assert cli.main(["batch", "--input", str(tmp_path / "empty")]) == cli.EXIT_USAGE


def test_needs_review_exit_code(tmp_path, monkeypatch, synthetic_png):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ABBY_API_KEY", "cli-secret-key-987654")
    monkeypatch.setattr(cli, "_engine", lambda s: InspectionEngine(s, client=FakeClient(primary=synthetic_response(device=None))))
    assert cli.main(["inspect", "--image", str(synthetic_png), "--output", str(tmp_path / "o")]) == cli.EXIT_REVIEW
