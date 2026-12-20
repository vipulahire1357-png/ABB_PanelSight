"""Offline command line: python -m hierarchical_comparison compare ...

Exit codes: 0 PASS, 3 REVIEW, 6 FAIL, 4 ERROR, 2 usage error. Output paths must be new.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .engine import compare_hierarchical


def _new(path: str) -> Path:
    p = Path(path)
    if p.exists():
        raise SystemExit(f"Output path already exists: {p}")
    return p


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="hierarchical_comparison", description="Offline Phase 4 hierarchical comparison")
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("compare")
    c.add_argument("--reference-metadata", required=True)
    c.add_argument("--inspection-metadata", required=True)
    c.add_argument("--reference-image", required=True)
    c.add_argument("--inspection-image", required=True)
    c.add_argument("--reference-spatial", required=True)
    c.add_argument("--inspection-spatial", required=True)
    c.add_argument("--slot-model", required=True)
    c.add_argument("--reference-verification")
    c.add_argument("--inspection-verification")
    c.add_argument("--attestations", help="JSON file containing a list of absence attestations")
    c.add_argument("--spatial-config")
    c.add_argument("--config")
    c.add_argument("--out", required=True)
    c.add_argument("--annotated")
    args = parser.parse_args(argv)
    out = _new(args.out)
    annotated = _new(args.annotated) if args.annotated else None
    attestations = json.loads(Path(args.attestations).read_text("utf-8")) if args.attestations else []
    result = compare_hierarchical(
        args.reference_metadata, args.inspection_metadata, args.reference_image, args.inspection_image,
        reference_spatial=args.reference_spatial, inspection_spatial=args.inspection_spatial, slot_model=args.slot_model,
        reference_verification=args.reference_verification, inspection_verification=args.inspection_verification,
        absence_attestations=attestations, spatial_config=args.spatial_config, config=args.config)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x", encoding="utf-8") as fh:
        fh.write(result.to_json())
    if annotated is not None and result.status.value != "ERROR":
        import cv2
        from .visualization import render_comparison
        if not cv2.imwrite(str(annotated), render_comparison(result, args.inspection_image)):
            print("Annotation could not be written", file=sys.stderr)
    print(result.status_reason)
    return {"PASS": 0, "REVIEW": 3, "FAIL": 6, "ERROR": 4}[result.status.value]


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
