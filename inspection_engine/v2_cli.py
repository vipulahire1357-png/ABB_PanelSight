"""Standalone opt-in hierarchical inspection and offline evaluation."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from .config import load_settings
from .exceptions import PanelSightError
from .exporter import atomic_write_json, create_run_dir, export_inspection
from .redaction import redact
from .schemas import ProcessingStatus
from .v2_engine import AdvancedInspectionEngine, AdvancedInspectionOptions
from .v2_evaluation import evaluate_v2, load_predictions, load_truth_pairs, operational_metrics
from .v2_schemas import PerceptionV2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m inspection_engine.v2_cli",
                                     description="Hierarchical perception v2")
    parser.add_argument("--env-file", default=None)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("inspect", "batch"):
        p = commands.add_parser(command, help="Send cropped images to ABBY")
        p.add_argument("--image" if command == "inspect" else "--input", required=True)
        p.add_argument("--profile", choices=("auto", "terminal_block", "mcb", "fuse"), default="auto")
        p.add_argument("--device-name", help="Registered device name, stored separately from OCR")
        p.add_argument("--visibility-threshold", type=float)
        p.add_argument("--output", type=Path)
        p.add_argument("--allow-live", action="store_true", help="Authorize sending the selected images to ABBY")
        if command == "batch":
            p.add_argument("--recursive", action="store_true")
    p = commands.add_parser("evaluate", help="Evaluate saved v2 metadata without network access")
    p.add_argument("--predictions", type=Path, required=True, help="Metadata file or output directory")
    p.add_argument("--ground-truth", type=Path, help="Manually verified annotation file or directory")
    p.add_argument("--iou", type=float, default=.5)
    p.add_argument("--output", type=Path, help="Write a new report file")
    p = commands.add_parser("annotate", help="Regenerate an overlay without network access")
    p.add_argument("--image", type=Path, required=True)
    p.add_argument("--metadata", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p = commands.add_parser("crop", help="Prepare a manually specified crop without network access")
    p.add_argument("--image", type=Path, required=True)
    p.add_argument("--box", type=int, nargs=4, metavar=("X0", "Y0", "X1", "Y1"), required=True)
    p.add_argument("--output", type=Path, required=True, help="New PNG file")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "crop":
            import io
            from .exporter import atomic_write_bytes
            from .image_processing import load_image

            settings = load_settings(args.env_file)
            loaded = load_image(args.image, settings=settings)
            x0, y0, x1, y1 = args.box
            w, h = loaded.size
            if args.output.suffix.lower() != ".png" or not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
                raise ValueError("Use a valid half-open image box and a new PNG output")
            if min(x1 - x0, y1 - y0) < settings.min_side_px:
                raise ValueError("Crop is smaller than the configured minimum image size")
            buffer = io.BytesIO()
            loaded.rgb.crop((x0, y0, x1, y1)).save(buffer, format="PNG")
            atomic_write_bytes(args.output, buffer.getvalue())
            print(args.output)
            return 0
        if args.command == "evaluate":
            predictions = load_predictions(args.predictions)
            if not predictions:
                raise ValueError("No v2 predictions found")
            report = {"operational": operational_metrics(predictions), "accuracy": None}
            if args.ground_truth:
                pairs, missing = load_truth_pairs(args.ground_truth, predictions)
                report["unmatched_ground_truth"] = missing
                if pairs:
                    report["accuracy"] = evaluate_v2(pairs, args.iou)
            if args.output:
                atomic_write_json(args.output, report)
            print(json.dumps(report, indent=2, ensure_ascii=False))
            return 0
        if args.command == "annotate":
            import cv2
            from .annotation import annotate_v2
            from .exporter import atomic_write_bytes
            from .image_processing import load_image

            settings = load_settings(args.env_file)
            result = PerceptionV2.model_validate_json(args.metadata.read_text(encoding="utf-8"))
            loaded = load_image(args.image, settings=settings)
            if result.image is None or loaded.sha256 != result.image.sha256:
                raise ValueError("Image hash does not match the perception evidence")
            image = annotate_v2(loaded.as_array(), result)
            ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 95])
            if not ok:
                raise ValueError("Could not encode annotation")
            atomic_write_bytes(args.output, data.tobytes())
            print(args.output)
            return 0
        if not args.allow_live:
            print("Live inspection requires --allow-live. Images will be sent to ABBY.", file=sys.stderr)
            return 2
        from .cli import list_images

        if args.command == "inspect":
            images = [Path(args.image)]
            if not images[0].is_file():
                raise ValueError("Image file not found")
        else:
            folder = Path(args.input)
            if not folder.is_dir():
                raise ValueError("Input directory not found")
            images = list_images(folder, args.recursive)
            if not images:
                raise ValueError("No supported images found")
        options = AdvancedInspectionOptions(profile=args.profile, registered_device_name=args.device_name,
                                            visibility_threshold=args.visibility_threshold)
        settings = load_settings(args.env_file)
        settings.require_api_key()
        run = create_run_dir(args.output or settings.output_dir)
        results = AdvancedInspectionEngine(settings).inspect_batch_sync(images, options)
        for result in results:
            print(export_inspection(result, run, settings))
        if any(r.status == ProcessingStatus.ERROR for r in results):
            return 1
        return 2 if any(r.status == ProcessingStatus.NEEDS_REVIEW for r in results) else 0
    except ValidationError:
        print("Error: invalid v2 metadata or ground truth.", file=sys.stderr)
        return 1
    except (PanelSightError, ValueError, OSError) as exc:
        secrets = settings.secrets() if "settings" in locals() else []
        print(f"Error: {redact(exc, secrets)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
