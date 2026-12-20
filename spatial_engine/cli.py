"""Offline command line interface. No network access and no ABBY requests.

    python -m spatial_engine analyze metadata.json --out spatial.json [--config cfg.json]
                                     [--image crop.png --annotate overlay.png]
    python -m spatial_engine slots reference_metadata.json reference_spatial.json --reference-id ID
                                     --reference-version V --out slots.json [--admin defs.json] [--geometry g.json]
    python -m spatial_engine evaluate truth_dir_or_file spatial_dir_or_file
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from .engine import analyze_spatial, load_spatial_evidence, save_spatial_evidence
from .evaluation import SpatialTruth, evaluate_spatial
from .exceptions import SpatialError
from .io import MAX_PERCEPTION_BYTES, read_json, write_json_new, write_new
from .terminal_slots import generate_terminal_slot_model


def _files(path: Path, pattern: str) -> list[Path]:
    if path.is_file():
        return [path]
    if not path.is_dir():
        raise SpatialError("Input file or directory does not exist")
    files = []
    for file in path.rglob(pattern):
        if file.is_file():
            files.append(file)
            if len(files) > 1000:
                raise SpatialError("Evaluation exceeds the supported file count")
    return sorted(files)


def _new_outputs(*paths):
    resolved = [Path(p).resolve() for p in paths if p]
    if len(set(resolved)) != len(resolved) or any(p.exists() for p in resolved):
        raise FileExistsError("Output paths must be distinct and must not already exist")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="spatial_engine", description="PanelSight Phase 2 spatial intelligence")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze")
    a.add_argument("perception")
    a.add_argument("--out", required=True)
    a.add_argument("--config")
    a.add_argument("--image")
    a.add_argument("--annotate")
    s = sub.add_parser("slots")
    s.add_argument("perception")
    s.add_argument("spatial")
    s.add_argument("--reference-id", required=True)
    s.add_argument("--reference-version", required=True)
    s.add_argument("--admin")
    s.add_argument("--geometry")
    s.add_argument("--config")
    s.add_argument("--out", required=True)
    e = sub.add_parser("evaluate")
    e.add_argument("truth")
    e.add_argument("spatial")
    e.add_argument("--iou", type=float, default=0.5)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "analyze":
            if args.annotate and not args.image:
                raise SpatialError("--annotate requires --image")
            _new_outputs(args.out, args.annotate)
            data = read_json(args.perception, limit=MAX_PERCEPTION_BYTES)
            from .engine import coerce_perception
            perception = coerce_perception(data)
            # The original file carries the source-byte hash when orientation is enabled.
            ev = analyze_spatial(perception, args.config, image=args.image)
            overlay = None
            if args.annotate:
                import cv2
                from .annotation import annotate_spatial
                suffix = Path(args.annotate).suffix.lower()
                if suffix not in (".png", ".jpg", ".jpeg"):
                    raise SpatialError("Annotation output must be PNG or JPEG")
                ok, encoded = cv2.imencode(suffix, annotate_spatial(args.image, ev))
                if not ok:
                    raise SpatialError("Could not encode annotation")
                overlay = encoded.tobytes()
            save_spatial_evidence(ev, args.out)
            if overlay is not None:
                write_new(args.annotate, overlay)
            print(json.dumps(ev.summary.model_dump(mode="json")))
        elif args.cmd == "slots":
            def load(p):
                return read_json(p, limit=1024 * 1024) if p else []

            _new_outputs(args.out)
            model = generate_terminal_slot_model(
                read_json(args.perception, limit=MAX_PERCEPTION_BYTES), load_spatial_evidence(args.spatial),
                reference_id=args.reference_id, reference_version=args.reference_version,
                admin_definitions=load(args.admin), verified_geometry=load(args.geometry), config=args.config)
            write_json_new(args.out, model.model_dump(mode="json"))
            print(json.dumps({"quality": model.quality.status, **model.quality.counts}))
        else:
            evidence = {}
            for f in _files(Path(args.spatial), "*.json"):
                ev = load_spatial_evidence(f)
                if not ev.source.image_name or ev.source.image_name in evidence:
                    raise SpatialError("Predictions require unique image names")
                evidence[ev.source.image_name] = ev
            pairs, missing, seen = [], [], set()
            for f in _files(Path(args.truth), "*.json"):
                t = SpatialTruth.model_validate(read_json(f))
                if t.image in seen:
                    raise SpatialError("Ground truth requires unique image names")
                seen.add(t.image)
                (pairs.append((t, evidence[t.image])) if t.image in evidence else missing.append(t.image))
            if not pairs:
                raise SpatialError("No matching verified ground truth and predictions")
            print(json.dumps({"metrics": evaluate_spatial(pairs, args.iou), "missing_predictions": missing},
                             indent=2))
    except ValidationError:
        print("error: invalid evidence or ground truth", file=sys.stderr)
        return 2
    except (OSError, ValueError):
        print("error: invalid input or output path; existing files are never overwritten", file=sys.stderr)
        return 2
    except SpatialError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0
