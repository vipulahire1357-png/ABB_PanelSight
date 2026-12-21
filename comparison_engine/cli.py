"""Standalone comparison CLI (offline; no Django, no ABBY, no credentials).

Exit codes: 0 PASS, 3 INCOMPLETE, 5 FAIL (manufacturing mismatch - not a software failure),
4 ERROR result (evidence invalid / comparison not performed), 2 usage or configuration error,
1 unexpected failure.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path

EXIT = {"PASS": 0, "REVIEW": 3, "INCOMPLETE": 3, "FAIL": 5, "ERROR": 4}


def _write(path: Path, data: bytes, overwrite: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not overwrite:
        raise FileExistsError(f"{path} exists; use --overwrite to replace it.")
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with tmp.open("xb") as fh:
            fh.write(data); fh.flush(); os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m comparison_engine", description="ABB PanelSight Phase 4 comparison engine")
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("compare", help="Compare one inspection against its Golden Reference")
    c.add_argument("--reference", required=True, help="Golden Reference metadata JSON")
    c.add_argument("--inspection", required=True, help="Inspection metadata JSON")
    c.add_argument("--reference-image", required=True, help="Golden Reference canonical crop (PNG)")
    c.add_argument("--inspection-image", required=True, help="Inspection canonical crop (PNG)")
    c.add_argument("--output", help="Write the comparison JSON here")
    c.add_argument("--overwrite", action="store_true")
    c.add_argument("--config", help="Comparison configuration JSON")
    c.add_argument("--hierarchical-config", help="Hierarchical comparison configuration JSON")
    for name in ("reference-spatial", "inspection-spatial", "slot-model", "spatial-config",
                 "reference-verification", "inspection-verification", "attestations"):
        c.add_argument("--" + name, help="Phase 4 evidence JSON")
    c.add_argument("--alignment", choices=["auto", "device_relative", "registration"], default="auto")
    c.add_argument("--no-diagnostics", action="store_true", help="Omit verbose matching/alignment diagnostics")
    c.add_argument("--visualize", help="Write a test visualization (PNG) of localization boxes")
    c.add_argument("--json", action="store_true", help="Print the full result JSON to stdout")
    e = sub.add_parser("evaluate", help="Run the synthetic evaluation benchmark")
    e.add_argument("--per-kind", type=int, default=10)
    e.add_argument("--output")
    e.add_argument("--overwrite", action="store_true")
    d = sub.add_parser("demo", help="Write synthetic example inputs and results")
    d.add_argument("--output-dir", required=True)
    args = parser.parse_args(argv)
    try:
        from .config import load_config
        from .engine import ComparisonEngine, ComparisonOptions
        if args.command == "compare":
            config = load_config(args.config)
            options = ComparisonOptions(alignment=args.alignment, include_diagnostics=not args.no_diagnostics)
            from hierarchical_comparison import is_hierarchical_evidence, compare_hierarchical
            ref, insp = Path(args.reference), Path(args.inspection)
            if is_hierarchical_evidence(ref, insp):
                ref_data, insp_data = json.loads(ref.read_bytes()), json.loads(insp.read_bytes())
                if (ref_data.get("metadata_schema_version") != "panelsight.golden_reference.v2" or
                        insp_data.get("metadata_schema_version") != "panelsight.inspection.v2"):
                    result = ComparisonEngine(config).error_result("UNSUPPORTED_SCHEMA", "Reference and inspection schemas differ.",
                                                                   ref, insp, options)
                else:
                    attestations = json.loads(Path(args.attestations).read_bytes()) if args.attestations else []
                    result = compare_hierarchical(ref, insp, args.reference_image, args.inspection_image,
                        reference_spatial=args.reference_spatial, inspection_spatial=args.inspection_spatial,
                        slot_model=args.slot_model, spatial_config=args.spatial_config,
                        reference_verification=args.reference_verification, inspection_verification=args.inspection_verification,
                        absence_attestations=attestations, config=args.hierarchical_config)
            else:
                result = ComparisonEngine(config).compare(ref, insp, Path(args.reference_image),
                                                          Path(args.inspection_image), options)
            text = result.to_json()
            if args.output:
                _write(Path(args.output), (text + "\n").encode("utf-8"), args.overwrite)
            if args.visualize and result.schema_version.startswith("panelsight.hierarchical_comparison.") and result.status.value != "ERROR":
                import cv2
                from hierarchical_comparison import render_comparison
                ok, buf = cv2.imencode(".png", render_comparison(result, args.inspection_image))
                if ok:
                    _write(Path(args.visualize), buf.tobytes(), args.overwrite)
            elif args.visualize and result.status.value != "ERROR":
                import cv2
                from .input_validation import load_image
                from .localization import draw_comparison
                img = draw_comparison(load_image(Path(args.inspection_image), role="Inspection").rgb, result)
                ok, buf = cv2.imencode(".png", img)
                if ok:
                    _write(Path(args.visualize), buf.tobytes(), args.overwrite)
            if args.json:
                print(text)
            else:
                s = result.summary
                print(f"{result.status.value}: {result.status_reason}")
                if result.schema_version.startswith("panelsight.hierarchical_comparison."):
                    print(f"defects={s.defects} incomplete={getattr(s, 'incomplete_findings', 0)} errors={s.errors} devices={s.inspection_devices}")
                else:
                    print(f"defects={s.defects} incomplete={getattr(s, 'incomplete_findings', 0)} errors={s.errors} matched={s.matched_ferrules}/{s.expected_ferrules}")
            return EXIT[result.status.value]
        if args.command == "evaluate":
            from .evaluation import evaluate, standard_scenarios
            report = evaluate(standard_scenarios(args.per_kind))
            text = json.dumps(report, indent=2)
            if args.output:
                _write(Path(args.output), (text + "\n").encode("utf-8"), args.overwrite)
            print(json.dumps({k: v for k, v in report.items() if k != "per_scenario"}, indent=2))
            return 0
        if args.command == "demo":
            from .examples import write_examples
            for path in write_examples(Path(args.output_dir)):
                print(path)
            return 0
    except (ValueError, FileExistsError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # pragma: no cover
        print(f"unexpected failure: {type(exc).__name__}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
