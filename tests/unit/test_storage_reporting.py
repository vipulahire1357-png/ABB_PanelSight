import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from panelsight.inspection.pipeline import InspectionPipeline
from panelsight.inspection.review import ReviewNotAuthorized, record_review
from panelsight.reporting.exporter import export_zip, legacy_image_v1
from panelsight.storage.db import Database, DuplicateInspectionError
from panelsight.utils.fsutil import atomic_write_text, safe_join, unique_dir, unique_path
from tests.conftest import REF_PATH, SAMPLES, make_settings


@pytest.fixture
def done(tmp_path):
    s = make_settings(tmp_path)
    db = Database(s.resolve(s.db_path))
    pl = InspectionPipeline(s, db=db)
    prep = pl.prepare([SAMPLES / "panel_mismatch.png"], REF_PATH, "op.one", "PRJ-1", "PNL-1", "INS-TEST-1")
    res = pl.run(prep)
    return s, db, res


def test_persistence_and_history(done):
    s, db, res = done
    loaded = db.load_result("INS-TEST-1")
    assert loaded.verdict == res.verdict and loaded.reference_hash == res.reference_hash
    assert loaded.images[0].sha256 == res.images[0].sha256 and loaded.crops[0].marks
    assert db.list_inspections("PRJ-1")[0]["inspection_id"] == "INS-TEST-1"
    assert db.list_inspections("nomatch") == []
    assert db.list_inspections(date_from="2000-01-01", date_to="2999-12-31")
    with sqlite3.connect(s.resolve(s.db_path)) as c:
        n_checks = c.execute("SELECT COUNT(*) FROM checks WHERE inspection_id='INS-TEST-1'").fetchone()[0]
        n_metrics = c.execute("SELECT COUNT(*) FROM request_metrics").fetchone()[0]
    assert n_checks == len(res.checks) and n_metrics == len(res.request_metrics)


def test_duplicate_id_rejected_and_results_immutable(done):
    s, db, res = done
    with pytest.raises(DuplicateInspectionError):
        db.save_result(res)
    with sqlite3.connect(s.resolve(s.db_path)) as c, pytest.raises(sqlite3.DatabaseError, match="immutable"):
        c.execute("UPDATE inspections SET verdict='PASS' WHERE inspection_id='INS-TEST-1'")


def test_reviews_append_only_and_original_kept(done):
    s, db, res = done
    rv = record_review(db, s, "INS-TEST-1", "qa.reviewer", "Confirmed swapped ferrules on bench.", "REWORK_AND_REINSPECT")
    assert rv.authorized is False and rv.simulated is True  # simulated never authorized
    loaded = db.load_result("INS-TEST-1")
    assert loaded.verdict == res.verdict and len(loaded.reviews) == 1
    assert (Path(res.output_dir) / "reviews" / f"{rv.review_id}.json").is_file()
    with sqlite3.connect(s.resolve(s.db_path)) as c, pytest.raises(sqlite3.DatabaseError, match="append-only"):
        c.execute("DELETE FROM reviews")


def test_production_review_requires_authorization(done, tmp_path):
    s, db, res = done
    prod = s.model_copy(update={"app_mode": "production", "vision_provider": "abby"})
    with pytest.raises(ReviewNotAuthorized):
        record_review(db, prod, "INS-TEST-1", "someone", "reason text", "ACCEPT")


def test_migrations_idempotent_and_backup(done, tmp_path):
    s, db, _ = done
    assert Database(s.resolve(s.db_path)).schema_version() == db.schema_version() == 2
    b = db.backup(tmp_path / "bk" / "copy.db")
    assert Database(b).load_result("INS-TEST-1") is not None


def test_report_structure_and_zip(done):
    _, _, res = done
    out = Path(res.output_dir)
    for d in ("original_images", "annotated_images", "crops", "marked_crops", "evidence", "extraction_v1"):
        assert any((out / d).iterdir()), d
    full = json.loads((out / "inspection.json").read_text())
    assert full["schema_version"] == "panelsight.inspection.v1" and full["verdict"] == "FAIL"
    summ = json.loads((out / "inspection_summary.json").read_text())
    assert summ["simulated"] is True and summ["release_authorized"] is False
    assert (out / "metrics.csv").read_text().startswith("request_id,correlation_id,crop_id")
    assert any(e.get("file") for i in full["issues"] for e in i["evidence"])
    z1, z2 = export_zip(out), export_zip(out)
    assert z1 != z2 and z1.exists()  # never overwrites
    with zipfile.ZipFile(z1) as zf:
        assert zf.testzip() is None and f"{out.name}/inspection.json" in zf.namelist()


def test_legacy_image_v1_compatibility(done):
    _, _, res = done
    doc = legacy_image_v1(res, "image_001")
    assert doc["schema_version"] == "panelsight.image.v1"
    assert set(doc["image"]) == {"file_name", "width_px", "height_px", "roi_xyxy_px"}
    assert {d["type"] for d in doc["detections"]} == {"device", "device_id_label", "ferrule"}
    assert all(d["text"] is None for d in doc["detections"] if d["type"] == "device")


def test_output_dirs_never_overwritten(done, tmp_path):
    s, db, res = done
    a = unique_dir(tmp_path / "x")
    b = unique_dir(tmp_path / "x")
    assert a != b and a.exists() and b.exists()
    f = tmp_path / "f.txt"
    f.write_text("1")
    assert unique_path(f) == tmp_path / "f_2.txt"


def test_fs_safety(tmp_path):
    with pytest.raises(ValueError):
        safe_join(tmp_path, "..", "etc")
    atomic_write_text(tmp_path / "a" / "b.txt", "hello")
    assert (tmp_path / "a" / "b.txt").read_text() == "hello"
    assert not list((tmp_path / "a").glob(".tmp_*"))
