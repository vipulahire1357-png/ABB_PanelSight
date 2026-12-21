import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.test import TestCase

from tests import test_inspection_history as fixtures
from webapp.models import ComparisonResult, Inspection
from webapp.services.backup import create_backup, restore_backup, verify_backup
from webapp.services.comparison import compare_inspection
from webapp.services.integrity_audit import audit_evidence
from webapp.services.review import load_report, result_listing


class IntegrityAuditTests(TestCase):
    _class_folder = fixtures.InspectionHistoryTests._class_folder
    _create_reference = fixtures.InspectionHistoryTests._create_reference
    _create_inspection = fixtures.InspectionHistoryTests._create_inspection
    make_inspection = fixtures.InspectionHistoryTests.make_inspection
    setUp = fixtures.InspectionHistoryTests.setUp

    def test_audit_checks_files_and_current_pointer_without_repair(self):
        compare_inspection(self.inspection.id)
        self.inspection.refresh_from_db()
        report = audit_evidence()
        self.assertTrue(report["ok"], report)
        path = self.root / self.inspection.current_comparison.result_path
        path = self.folder / self.inspection.current_comparison.result_path
        path.write_bytes(b"corrupted")
        (self.folder / "Images" / "unregistered.png").write_bytes(b"orphan")
        result = audit_evidence()
        codes = {item["code"] for item in result["issues"]}
        self.assertIn("invalid_report", codes)
        self.assertIn("unregistered_file", codes)
        self.assertEqual(path.read_bytes(), b"corrupted")

    def test_pass_requires_registered_report_file(self):
        compare_inspection(self.inspection.id)
        self.inspection.refresh_from_db()
        record = self.inspection.current_comparison
        ComparisonResult.objects.filter(pk=record.pk).update(result_path="")
        record.refresh_from_db()
        self.assertIsNotNone(load_report(self.inspection, record, verify_file=False)[1])
        _, summary, _ = result_listing(self.project)
        self.assertEqual(summary["matches"], 0)
        self.assertEqual(summary["total"], 1)
        self.assertEqual(summary["defects"], 0)
        from webapp.services.comparison import panel_overview
        self.assertEqual(panel_overview(self.project, self.inspection.panel_id)["panel_status"], "ERROR")

    def test_corrupt_cross_reference_pointer_is_never_pass(self):
        compare_inspection(self.inspection.id)
        second = self.make_inspection("SECOND")
        compare_inspection(second.id)
        second.refresh_from_db()
        Inspection.objects.filter(pk=self.inspection.pk).update(current_comparison=second.current_comparison)
        self.assertFalse(audit_evidence()["ok"])
        _, summary, _ = result_listing(self.project, panel=self.inspection.panel_id)
        self.assertEqual(summary["matches"], 0)

    def test_modified_report_with_preserved_timestamp_is_not_cached(self):
        compare_inspection(self.inspection.id)
        self.inspection.refresh_from_db()
        _, summary, _ = result_listing(self.project)
        self.assertEqual(summary["matches"], 1)
        path = self.folder / self.inspection.current_comparison.result_path
        stat = path.stat()
        raw = path.read_bytes()
        path.write_bytes(bytes([raw[0] ^ 1]) + raw[1:])
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        _, summary, _ = result_listing(self.project)
        self.assertEqual(summary["matches"], 0)


def test_backup_restore_isolated_and_detects_tampering(tmp_path):
    database = tmp_path / "original.sqlite3"
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE records (id INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO records VALUES (1)")
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    (evidence / "metadata.json").write_bytes(b'{"synthetic":true}')
    settings = SimpleNamespace(DATABASES={"default": {"NAME": database}}, REFERENCE_ROOT=evidence,
                               MEDIA_ROOT=tmp_path / "drafts")
    with patch("webapp.services.backup.settings", settings):
        with pytest.raises(ValueError):
            create_backup(tmp_path / "backup")
        with pytest.raises(ValueError):
            create_backup(evidence / "backup", quiesced=True)
        backup = create_backup(tmp_path / "backup", quiesced=True)
        assert verify_backup(backup)["schema_version"] == "panelsight.backup.v1"
        restore = restore_backup(backup, tmp_path / "restored")
        with sqlite3.connect(restore / "database.sqlite3") as db:
            assert db.execute("SELECT id FROM records").fetchone() == (1,)
        assert (restore / "evidence" / "metadata.json").read_bytes() == (evidence / "metadata.json").read_bytes()
        with pytest.raises(FileExistsError):
            restore_backup(backup, restore)
        (backup / "evidence" / "metadata.json").write_bytes(b"tampered")
        with pytest.raises(ValueError):
            verify_backup(backup)
        assert evidence.joinpath("metadata.json").read_bytes() == b'{"synthetic":true}'


def test_dataset_split_leakage_and_saved_evaluation(tmp_path):
    from validation.synthetic import create
    from validation.evaluate import evaluate_saved, read_dataset
    root = tmp_path / "dataset"
    create(root)
    report = evaluate_saved(root / "manifest.json", root / "predictions", "test", .5)
    assert report["samples"] == 2 and report["ferrule_recall"] == 1
    assert report["incorrect_confident_ocr_rate"] > 0
    manifest = json.loads((root / "manifest.json").read_text())
    manifest["samples"][-1]["panel"] = manifest["samples"][0]["panel"]
    (root / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="crosses"):
        read_dataset(root / "manifest.json")


def test_outcome_denominators_include_review_and_error():
    from collections import Counter
    from comparison_engine.evaluation import outcome_metrics
    metrics = outcome_metrics(Counter({("FAIL", "PASS"): 1, ("FAIL", "REVIEW"): 1,
                                       ("PASS", "ERROR"): 1, ("PASS", "PASS"): 1}))
    assert metrics["false_pass_rate"] == .5
    assert metrics["automatic_coverage"] == .5
    assert metrics["automatic_accuracy"] == .5
    assert metrics["incomplete_rate"] == .25 and metrics["error_rate"] == .25


def test_evidence_publication_never_overwrites_concurrent_writers(tmp_path):
    from webapp.services.storage import write_bytes
    target = tmp_path / "evidence.json"

    def publish(number):
        try:
            write_bytes(target, str(number).encode())
            return number
        except FileExistsError:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        winners = [number for number in pool.map(publish, range(20)) if number is not None]
    assert len(winners) == 1
    assert target.read_bytes() == str(winners[0]).encode()


def test_comparison_rejects_missing_or_misbound_cases(tmp_path):
    from validation.synthetic import create
    from validation.comparison import run
    root = tmp_path / "dataset"
    create(root)
    manifest = {"version": "panelsight.comparison_dataset.v1", "dataset": "manifest.json", "cases": []}
    path = root / "comparison.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="Every annotated sample"):
        run(path, "test")
    samples = json.loads((root / "manifest.json").read_text())["samples"]
    for sample in samples:
        manifest["cases"].append({"sample_id": sample["id"], "expected_status": "PASS",
            "reference_metadata": "unused.json", "inspection_metadata": "unused.json",
            "reference_image": "unused.png", "inspection_image": "images/synthetic-0.png"})
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="does not bind"):
        run(path, "test")
