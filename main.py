"""ABB PanelSight - entry point.

GUI:        python main.py            (uses .env)
Demo GUI:   python main.py --demo     (mock provider, synthetic samples, no API key)
Headless:   python main.py --headless --images sample_images/panel_pass.png --reference references/example_reference.json
Extraction: python main.py --extract --images img1.jpg img2.jpg   (legacy panelsight.image.v1)
Utilities:  python main.py --init-db | --health
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if sys.version_info < (3, 10):
    sys.exit("ABB PanelSight requires Python 3.11 (3.10+ minimum).")

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from panelsight import __version__  # noqa: E402
from panelsight.config import ConfigError, load_settings  # noqa: E402


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=f"ABB PanelSight {__version__}")
    ap.add_argument("--demo", action="store_true", help="Explicit demo mode: mock provider, synthetic data, no API key")
    ap.add_argument("--headless", action="store_true", help="Run one inspection without GUI")
    ap.add_argument("--extract", action="store_true", help="Legacy panelsight.image.v1 extraction (no reference comparison)")
    ap.add_argument("--init-db", action="store_true", help="Initialise / migrate the SQLite database and exit")
    ap.add_argument("--health", action="store_true", help="Run offline installation health check and exit")
    ap.add_argument("--test-images", action="store_true", help="Pre-load all images in sample_images/")
    ap.add_argument("--images", nargs="*", default=[], help="Image files")
    ap.add_argument("--reference", default="references/example_reference.json")
    ap.add_argument("--rois", help="ROI JSON: {'rois':[{'image_index':0,'roi_type':..,'bbox':[x1,y1,x2,y2]}]}; default auto")
    ap.add_argument("--operator", default="cli.operator")
    ap.add_argument("--project", default="CLI-PROJECT")
    ap.add_argument("--panel", default="CLI-PANEL")
    ap.add_argument("--inspection-id")
    ap.add_argument("--zip", action="store_true", help="Also export the inspection ZIP (headless)")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    overrides = {"app_mode": "demo", "vision_provider": "mock"} if args.demo else None
    try:
        settings = load_settings(overrides=overrides)
    except ConfigError as exc:
        print(f"CONFIGURATION ERROR: {exc}", file=sys.stderr)
        return 2
    settings.ensure_dirs()
    from panelsight.utils.logging_setup import setup_logging
    setup_logging(settings.resolve(settings.log_dir), settings.log_level, settings.secrets())
    from panelsight.storage.db import Database
    db = Database(settings.resolve(settings.db_path))

    if args.init_db:
        print(f"Database ready: {settings.resolve(settings.db_path)} (schema v{db.schema_version()})")
        return 0
    if args.health:
        from scripts.health_check import run_health
        return run_health(settings)

    images = [Path(p) for p in args.images]
    if args.test_images:
        d = settings.resolve(settings.sample_images_dir)
        images += sorted(p for p in d.glob("*") if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".bmp"})

    if args.extract:
        from panelsight.inspection.extraction import run_extraction
        if not images:
            print("--extract requires --images or --test-images", file=sys.stderr)
            return 2
        try:
            out = run_extraction(settings, images)
        except ConfigError as exc:
            print(f"CONFIGURATION ERROR: {exc}", file=sys.stderr)
            return 2
        print(f"Extraction written to {out}")
        return 0

    if args.headless:
        from panelsight.inspection.pipeline import InspectionPipeline
        from panelsight.reporting.exporter import export_zip
        if not images:
            print("--headless requires --images or --test-images", file=sys.stderr)
            return 2
        rois = json.loads(Path(args.rois).read_text(encoding="utf-8"))["rois"] if args.rois else None
        try:
            pl = InspectionPipeline(settings, db=db)
            ref = Path(args.reference)
            prep = pl.prepare(images, ref if ref.is_absolute() else PROJECT_ROOT / ref, args.operator, args.project,
                              args.panel, args.inspection_id, rois)
            res = pl.run(prep, progress=lambda st, d, t: print(f"  [{d}/{t}] {st}"))
        except ConfigError as exc:
            print(f"CONFIGURATION ERROR: {exc}", file=sys.stderr)
            return 2
        except Exception as exc:
            print(f"INSPECTION ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 3
        print(f"\nInspection {res.inspection_id}: {res.verdict.value} ({res.execution_state.value})"
              f"{'  [SIMULATED]' if res.simulated else ''}")
        for r in res.verdict_reasons:
            print("  -", r)
        for i in res.issues:
            if i.severity.value != "INFO":
                print(f"  {i.severity.value:6} {i.code.value}: {i.message}")
        print(f"Output: {res.output_dir}")
        if args.zip and res.output_dir:
            print(f"ZIP: {export_zip(Path(res.output_dir))}")
        return {"PASS": 0, "FAIL": 10, "REVIEW": 11, "ERROR": 12}[res.verdict.value]

    try:
        import tkinter  # noqa: F401
    except ImportError:
        print("Tkinter is not available in this Python installation.", file=sys.stderr)
        return 4
    from panelsight.ui.app import run_app
    run_app(settings, db, images or None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
