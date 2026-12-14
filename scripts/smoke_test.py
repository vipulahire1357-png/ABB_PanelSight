"""Offline end-to-end smoke test (mock provider, synthetic images, temp output/DB). No network access.
Usage: python scripts/smoke_test.py [--keep]"""
from __future__ import annotations

import json
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from panelsight.config import load_settings  # noqa: E402
from panelsight.inspection.pipeline import InspectionPipeline  # noqa: E402
from panelsight.reporting.exporter import export_zip  # noqa: E402
from panelsight.storage.db import Database  # noqa: E402

REF = ROOT / "references" / "example_reference.json"
IMG = ROOT / "sample_images"

SCENARIOS = [
    # name, image, mock scenario, drop roi type, expected verdict
    ("1 successful matching inspection", "panel_pass.png", "truth", None, "PASS"),
    ("2 confirmed mismatch", "panel_mismatch.png", "truth", None, "FAIL"),
    ("3 unreadable label (glare)", "panel_glare.png", "truth", None, "REVIEW"),
    ("4 missing required evidence (no lower-row ROI)", "panel_pass.png", "truth", "lower_terminal_row", "REVIEW"),
    ("5 invalid model response", "panel_pass.png", "invalid_response", None, "ERROR"),
    ("6 API failure (HTTP 503 after retries)", "panel_pass.png", "server_error", None, "ERROR"),
    ("7 missing ferrule detection", "panel_missing_ferrule.png", "truth", None, "REVIEW"),
    ("8 wrong device ID", "panel_wrong_device_id.png", "truth", None, "FAIL"),
]


def main(keep: bool = False) -> int:
    tmp = Path(tempfile.mkdtemp(prefix="panelsight_smoke_"))
    failures = 0
    rows = []
    for name, img, scenario, drop, expected in SCENARIOS:
        s = load_settings(env_file=Path("__none__"), use_os_environ=False, overrides={
            "app_mode": "demo", "vision_provider": "mock", "mock_scenario": scenario, "mock_latency_s": 0.0,
            "output_dir": tmp / "output", "data_dir": tmp, "log_dir": tmp / "logs", "db_path": tmp / "smoke.db",
            "backoff_base_s": 0.01, "backoff_max_s": 0.05, "max_retries": 2})
        db = Database(s.resolve(s.db_path))
        pl = InspectionPipeline(s, db=db)
        rois = None
        if drop:
            from panelsight.imaging.preprocessing import load_image
            props = pl.auto_rois(load_image(IMG / img, "x"))
            rois = [{"image_index": 0, "roi_type": r.roi_type.value, "bbox": r.bbox_xyxy_px}
                    for r in props if r.roi_type.value != drop]
        prep = pl.prepare([IMG / img], REF, "smoke.operator", "SMOKE", "PANEL-1", None, rois)
        res = pl.run(prep)
        ok = res.verdict.value == expected
        failures += not ok
        out = Path(res.output_dir)
        required = ["inspection.json", "inspection_summary.json", "metrics.csv", "original_images", "annotated_images",
                    "crops", "marked_crops", "evidence", "extraction_v1"]
        missing = [r for r in required if not (out / r).exists()]
        if missing:
            failures += 1
            ok = False
        stored = db.load_result(res.inspection_id)
        if stored is None or stored.verdict != res.verdict:
            failures += 1
            ok = False
        rows.append((name, expected, res.verdict.value, res.execution_state.value, "OK" if ok else "MISMATCH", missing))
    z = export_zip(Path(res.output_dir))
    with zipfile.ZipFile(z) as zf:
        zip_ok = zf.testzip() is None and any(n.endswith("inspection.json") for n in zf.namelist())
    failures += not zip_ok
    print(f"{'Scenario':52} {'Expected':8} {'Actual':8} {'Execution':22} Result")
    for name, exp, act, st, r, missing in rows:
        print(f"{name:52} {exp:8} {act:8} {st:22} {r}{' missing ' + str(missing) if missing else ''}")
    print(f"Inspection ZIP export + integrity: {'OK' if zip_ok else 'FAILED'} ({z.name})")
    print(f"Artifacts: {tmp}" if keep else "")
    if not keep:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    print("SMOKE TEST", "PASSED" if failures == 0 else f"FAILED ({failures})")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main("--keep" in sys.argv))
