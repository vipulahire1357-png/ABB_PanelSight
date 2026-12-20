"""Offline usage example: python -m hierarchical_comparison.examples [--out NEW_DIR]

Builds the Phase 4 practical example synthetically (no ABBY request), runs the
comparison without and with an administrator absence attestation, and optionally
writes the JSON results and annotations to a new directory.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from .engine import compare_hierarchical
from .synthetic import build_case, terminal_group


def practical_example():
    reference = [terminal_group(100, 200, "X1", ["-X1-1", "-X1-2"]), terminal_group(200, 300, "X2", ["-X2-1", "-X2-2"])]
    inspection = [terminal_group(100, 200, "X1", ["-X1-2", "-X1-1"]),
                  terminal_group(200, 300, "X2", ["-X2-1", "-X2-2"], skip_up=(1,))]
    return build_case(reference, inspection, tag="practical-example")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", help="New output directory")
    args = parser.parse_args(argv)
    case = practical_example()
    first = compare_hierarchical(**case.kwargs)
    print(first.status_reason)
    slot = next(s for d in first.devices for s in d.upper.slots if s.slot_id == "REF-D02-U02")
    attestation = case.attest("ferrule_slot", slot.slot_id, slot.projected_expected_box_px)
    second = compare_hierarchical(**case.kwargs, absence_attestations=[attestation])
    print(second.status_reason)
    if args.out:
        import cv2
        from .visualization import render_comparison
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=False)
        for name, result in (("without_attestation", first), ("with_attestation", second)):
            (out / f"{name}.json").write_text(result.to_json(), encoding="utf-8")
            cv2.imwrite(str(out / f"{name}.png"), render_comparison(result, case.inspection_image))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
