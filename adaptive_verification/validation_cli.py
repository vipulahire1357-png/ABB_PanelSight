"""Run or inspect Phase 1–3 validation evidence. Live calls require --allow-live."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import io

from inspection_engine.config import load_settings
from inspection_engine.exceptions import PanelSightError
from inspection_engine.exporter import atomic_write_bytes, atomic_write_json
from inspection_engine.image_processing import load_image, SUPPORTED_FORMATS
from inspection_engine.v2_evaluation import VerifiedTruth
from inspection_engine.v2_schemas import PerceptionV2
from spatial_engine import SpatialError, load_spatial_evidence, verify_spatial_source
from .reconcile import validate_plan_source

from .schemas import VerificationEvidence
from .validation import diagnose, run_validation
from .inspection_summary import (
    InspectionSummary, SummaryConfig, build_inspection_summary, exclusion_report, summary_markdown,
)
from inspection_engine.validation import parse_model_json


def main(argv=None):
    parser = argparse.ArgumentParser(prog="panelsight-validate", description="Advanced inspection validation")
    sub = parser.add_subparsers(dest="command", required=True)
    inspect = sub.add_parser("inspect", help="Run the complete advanced pipeline on one original crop")
    inspect.add_argument("--image", type=Path, required=True)
    inspect.add_argument("--profile", choices=("auto", "terminal_block", "mcb", "fuse"), default="auto")
    inspect.add_argument("--output", type=Path, required=True, help="New directory for evidence")
    inspect.add_argument("--allow-live", action="store_true", help="Authorize sending the image to ABBY")
    inspect.add_argument("--ground-truth", type=Path, help="Independently verified v2 ground truth")
    inspect.add_argument("--exclusions", type=Path, help="Summary configuration with explicit ignore regions")
    replay = sub.add_parser("diagnose", help="Inspect saved evidence without network access")
    replay.add_argument("--run", type=Path, required=True)
    replay.add_argument("--ground-truth", type=Path)
    args = parser.parse_args(argv)
    try:
        truth = (VerifiedTruth.model_validate_json(args.ground_truth.read_text(encoding="utf-8"))
                 if args.ground_truth else None)
        if args.command == "diagnose":
            p = PerceptionV2.model_validate_json((args.run / "perception.json").read_text(encoding="utf-8"))
            originals = list(args.run.glob("source.*")) or list(args.run.glob("original.*"))
            if p.image and (len(originals) != 1 or hashlib.sha256(originals[0].read_bytes()).hexdigest() != p.image.sha256):
                raise ValueError("Original crop does not match the perception evidence")
            spatial = (load_spatial_evidence(args.run / "spatial.json")
                       if (args.run / "spatial.json").exists() else None)
            verification = (VerificationEvidence.model_validate_json(
                (args.run / "verification.json").read_text(encoding="utf-8"))
                if (args.run / "verification.json").exists() else None)
            if verification:
                verification.require_integrity()
                if spatial is None:
                    raise ValueError("Verification evidence requires spatial evidence")
                validate_plan_source(verification.plan, p, spatial)
            if spatial and not verify_spatial_source(spatial, p):
                raise ValueError("Spatial evidence does not match perception")
            summary = None
            if (args.run / "summary_table.json").exists():
                summary = InspectionSummary.model_validate_json(
                    (args.run / "summary_table.json").read_text(encoding="utf-8"))
                summary.require_integrity()
                rebuilt = build_inspection_summary(p, spatial, verification, image_metadata=p.image,
                                                   config=summary.config)
                if rebuilt != summary:
                    raise ValueError("Summary does not match its source evidence")
            report = diagnose(p, spatial, verification, annotation_ok=(args.run / "annotated.png").is_file(),
                              truth=truth, summary=summary)
            print(json.dumps(report, indent=2, ensure_ascii=False))
            return 0
        if not args.allow_live:
            raise ValueError("Live inspection requires --allow-live")
        if args.output.exists():
            raise FileExistsError("Output directory already exists")
        settings = load_settings()
        loaded = load_image(args.image, settings=settings)
        config = SummaryConfig.model_validate_json(args.exclusions.read_text(encoding="utf-8")) if args.exclusions else None
        if config and any(r.box_px[2] > loaded.size[0] or r.box_px[3] > loaded.size[1] for r in config.ignore_regions):
            raise ValueError("Exclusion region exceeds the input image")
        if truth:
            if truth.image != loaded.name:
                raise ValueError("Ground-truth image name differs from the input")
            w, h = loaded.size
            if any(b[2] > w or b[3] > h for b in [d.box for d in truth.devices] + [f.box for f in truth.ferrules]):
                raise ValueError("Ground-truth boxes exceed the input dimensions")
        args.output.mkdir(parents=True, exist_ok=False)
        source_name = "source" + SUPPORTED_FORMATS.get(loaded.source_format or "", ".bin")
        atomic_write_bytes(args.output / source_name, loaded.source_bytes)
        original = io.BytesIO()
        loaded.rgb.save(original, format="PNG")
        atomic_write_bytes(args.output / "original.png", original.getvalue())
        run = run_validation(loaded.source_bytes, profile=args.profile, name=loaded.name, settings=settings,
                             truth=truth, summary_config=config)
        data = run.structured()
        raw = data["perception"]["raw_provider_evidence"]["text"]
        atomic_write_bytes(args.output / "primary_response.redacted.txt", (raw or "").encode("utf-8"))
        for key in ("perception", "spatial", "verification", "findings"):
            if data[key] is not None:
                atomic_write_json(args.output / f"{key}.json", data[key])
        if run.summary:
            atomic_write_json(args.output / "summary_table.json", data["summary"])
            atomic_write_bytes(args.output / "summary_table.md", summary_markdown(run.summary).encode("utf-8"))
            atomic_write_json(args.output / "exclusions.json", exclusion_report(run.summary))
        atomic_write_json(args.output / "metrics.json", {
            "inspection_id": data["perception"]["inspection_id"],
            "summary_sha256": run.summary.summary_sha256 if run.summary else None,
            "operational": run.findings["operational"], "accuracy": run.findings["accuracy"],
            "exclusion_truth": run.findings["exclusion_truth"],
            "false_device_detection_rate": run.findings["false_device_detection_rate"]})
        raw_evidence = data["perception"]["raw_provider_evidence"]
        if raw_evidence["parsed"] and raw_evidence["text"]:
            parsed, _ = parse_model_json(raw_evidence["text"])
            atomic_write_json(args.output / "parsed_response.json", parsed)
        if run.annotation_png:
            atomic_write_bytes(args.output / "annotated.png", run.annotation_png)
        print(f"Evidence written to {args.output}")
        return 1 if data["perception"]["status"] == "ERROR" else 0
    except (OSError, ValueError, RuntimeError, SpatialError, PanelSightError) as exc:
        print(f"Validation failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
