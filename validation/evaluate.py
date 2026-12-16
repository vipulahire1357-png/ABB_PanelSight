"""Validate grouped datasets and evaluate saved predictions entirely offline."""
import argparse
import hashlib
import json
from pathlib import Path, PureWindowsPath

from pydantic import BaseModel, ConfigDict, Field
from PIL import Image, ImageOps

from inspection_engine.evaluation import evaluate
from inspection_engine.schemas import PerceptionResult


class Sample(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    image: str
    annotation: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    panel: str = Field(min_length=1)
    session: str = Field(min_length=1)
    split: str = Field(pattern=r"^(calibration|validation|test)$")


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(pattern=r"^panelsight\.dataset\.v1$")
    samples: list[Sample]


def contained(root, name):
    path = Path(name)
    if path.is_absolute() or PureWindowsPath(name).drive or "\\" in name or ".." in path.parts:
        raise ValueError("Dataset paths must be relative and contained.")
    candidate = root / path
    if candidate.resolve() != candidate or root not in candidate.parents:
        raise ValueError("Dataset paths cannot contain links or escape the dataset.")
    return candidate


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_dataset(manifest_path):
    path = Path(manifest_path).resolve()
    root = path.parent
    manifest = Manifest.model_validate_json(path.read_bytes())
    seen_ids, groups = set(), {}
    result = []
    for sample in manifest.samples:
        if sample.id in seen_ids:
            raise ValueError("Duplicate sample ID.")
        seen_ids.add(sample.id)
        for key in (("panel", sample.panel), ("session", sample.session), ("hash", sample.sha256)):
            if key in groups and groups[key] != sample.split:
                raise ValueError("A panel, capture session or image crosses dataset splits.")
            groups[key] = sample.split
        image = contained(root, sample.image)
        annotation = contained(root, sample.annotation)
        if digest(image) != sample.sha256:
            raise ValueError("Dataset image hash mismatch.")
        with Image.open(image) as im:
            if im.width * im.height > 80_000_000:
                raise ValueError("Dataset image exceeds the pixel limit.")
            width, height = ImageOps.exif_transpose(im).size
        truth = json.loads(annotation.read_text(encoding="utf-8"))
        if not isinstance(truth, dict) or truth.get("image") != image.name:
            raise ValueError("Annotation image identity differs.")
        device = truth.get("device")
        boxes = ([device["box"], device["id_box"]] if device else [])
        for row in ("upper", "lower"):
            if not isinstance(truth.get(row), list):
                raise ValueError("Both physical rows must be annotated.")
            for obs in truth[row]:
                if obs.get("visibility") not in ("visible", "occluded", "partial", "unreadable"):
                    raise ValueError("Each ferrule requires a visibility annotation.")
                boxes.append(obs["box"])
        for box in boxes:
            if (not isinstance(box, list) or len(box) != 4 or
                    any(type(x) is not int for x in box) or
                    not (0 <= box[0] < box[2] <= width and 0 <= box[1] < box[3] <= height)):
                raise ValueError("Ground truth contains an invalid pixel box.")
        result.append((sample, truth))
    return manifest, result


def evaluate_saved(manifest_path, predictions, split, threshold):
    manifest, samples = read_dataset(manifest_path)
    root = Path(predictions).resolve()
    pairs, corrections = [], 0
    for sample, truth in samples:
        if sample.split != split:
            continue
        raw = json.loads(contained(root, sample.id + ".json").read_text(encoding="utf-8"))
        data = raw.get("perception", raw)
        prediction = PerceptionResult.model_validate(data)
        if not prediction.image or prediction.image.sha256 != sample.sha256:
            raise ValueError("Prediction does not bind to its annotated image.")
        corrections += len(raw.get("corrections", [])) if "perception" in raw else 0
        pairs.append((truth, prediction))
    if not pairs:
        raise ValueError("The selected split has no samples.")
    report = evaluate(pairs, threshold)
    report.update({"dataset_version": manifest.version, "split": split,
                   "manual_corrections": corrections, "samples": len(pairs)})
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    v = sub.add_parser("validate")
    v.add_argument("--manifest", required=True)
    p = sub.add_parser("perception")
    p.add_argument("--manifest", required=True)
    p.add_argument("--predictions", required=True)
    p.add_argument("--split", choices=["calibration", "validation", "test"], required=True)
    p.add_argument("--iou", type=float, default=0.5)
    s = sub.add_parser("make-synthetic")
    s.add_argument("--destination", required=True)
    sub.add_parser("schema")
    args = parser.parse_args()
    try:
        if args.command == "schema":
            result = Manifest.model_json_schema()
        elif args.command == "make-synthetic":
            from .synthetic import create
            create(Path(args.destination))
            result = {"created": True}
        elif args.command == "validate":
            manifest, samples = read_dataset(args.manifest)
            result = {"version": manifest.version, "samples": len(samples), "valid": True}
        else:
            result = evaluate_saved(args.manifest, args.predictions, args.split, args.iou)
        print(json.dumps(result, indent=2))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(1, f"Validation failed ({type(exc).__name__}). Check the dataset and paths.\n")


if __name__ == "__main__":
    main()
