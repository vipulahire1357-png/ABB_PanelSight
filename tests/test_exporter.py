import json
import logging

import cv2
import numpy as np

from inspection_engine.engine import InspectionEngine
from inspection_engine.exceptions import AbbyAuthError
from inspection_engine.exporter import atomic_write_bytes, create_run_dir, export_inspection, safe_name, unique_child_dir
from inspection_engine.redaction import RedactingFilter, redact

import pytest

from .conftest import TEST_KEY, FakeClient, make_synthetic_image, synthetic_response


def test_export_layout_and_original_preserved(settings, synthetic_png):
    res = InspectionEngine(settings, client=FakeClient(primary=synthetic_response())).inspect_sync(synthetic_png)
    run_dir = create_run_dir(settings.output_dir)
    folder = export_inspection(res, run_dir, settings)
    names = sorted(p.name for p in folder.iterdir())
    assert names == ["annotated.jpg", "metadata.json", "metrics.json", "original.jpg", "source.png"]
    assert (folder / "source.png").read_bytes() == synthetic_png.read_bytes()
    original = cv2.cvtColor(cv2.imread(str(folder / "original.jpg")), cv2.COLOR_BGR2RGB)
    diff = np.abs(original.astype(int) - make_synthetic_image().astype(int)).mean()
    assert diff < 2.0  # no annotations, only JPEG noise
    meta = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
    assert meta["schema_version"] == "panelsight.perception.v1" and meta["status"] == "COMPLETE"
    metrics = json.loads((folder / "metrics.json").read_text())
    assert metrics["metrics"]["export_s"] is not None
    assert not list(folder.glob("*.tmp")) and not list(folder.glob(".*"))


def test_export_collisions_never_overwrite(settings, synthetic_png):
    res = InspectionEngine(settings, client=FakeClient(primary=synthetic_response())).inspect_sync(synthetic_png)
    run_dir = create_run_dir(settings.output_dir)
    a = export_inspection(res, run_dir, settings)
    b = export_inspection(res, run_dir, settings)
    assert a != b and b.name == "synthetic_device_2"
    assert create_run_dir(settings.output_dir) != run_dir
    with pytest.raises(FileExistsError):
        atomic_write_bytes(a / "metadata.json", b"x")


def test_error_export_has_error_json(settings, synthetic_png):
    err = AbbyAuthError(f"HTTP 401 key={TEST_KEY}", status=401)
    res = InspectionEngine(settings, client=FakeClient(primary=err)).inspect_sync(synthetic_png)
    folder = export_inspection(res, create_run_dir(settings.output_dir), settings)
    assert (folder / "error.json").exists() and not (folder / "annotated.jpg").exists()
    for f in folder.iterdir():
        assert TEST_KEY.encode() not in f.read_bytes()


def test_safe_names():
    assert safe_name("../../etc/passwd") == "passwd"
    assert safe_name("CON.jpg") == "_CON"
    assert safe_name("my image (1).JPG") == "my_image_1"
    assert safe_name("") == "image"


def test_unique_child_dir(tmp_path):
    assert unique_child_dir(tmp_path, "a.jpg").name == "a"
    assert unique_child_dir(tmp_path, "a.png").name == "a_2"


def test_secret_redaction():
    text = f"Authorization: Bearer {TEST_KEY} and api_key={TEST_KEY}"
    out = redact(text, [TEST_KEY])
    assert TEST_KEY not in out and "REDACTED" in out
    assert "abcdefghijk123" not in redact("Bearer abcdefghijk123")


def test_logging_filter_redacts(caplog):
    logger = logging.getLogger("panelsight.test")
    logger.addFilter(RedactingFilter([TEST_KEY]))
    with caplog.at_level(logging.INFO, logger="panelsight.test"):
        logger.info("key is %s", TEST_KEY)
    assert TEST_KEY not in caplog.text and "REDACTED" in caplog.text
