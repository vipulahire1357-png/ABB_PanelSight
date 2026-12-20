"""Offline planning and evaluation, with explicitly authorized live verification."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from spatial_engine import SpatialError, load_spatial_evidence, load_terminal_slot_model
from spatial_engine.io import MAX_PERCEPTION_BYTES, read_json, write_json_new

from .evaluation import VerificationTruth, diagnostics, evaluate
from .inference import execute_plan
from .io import load_evidence, load_plan, save_evidence
from .planner import build_plan
from .reconcile import reconcile
from .schemas import AdaptiveConfig, Findings


def _planning_args(parser):
    parser.add_argument("perception")
    parser.add_argument("spatial")
    parser.add_argument("image")
    parser.add_argument("--config")
    parser.add_argument("--enable", action="store_true", help="Enable adaptive planning")
    parser.add_argument("--orientations")
    parser.add_argument("--reference-slots")
    parser.add_argument("--device-mapping")
    parser.add_argument("--reference-id")
    parser.add_argument("--reference-version")
    parser.add_argument("--spatial-config")
    parser.add_argument("--out", required=True)


def _inputs(args):
    p = read_json(args.perception, limit=MAX_PERCEPTION_BYTES)
    s = load_spatial_evidence(args.spatial)
    cfg = AdaptiveConfig.model_validate(read_json(args.config)) if args.config else AdaptiveConfig()
    if args.enable:
        cfg = cfg.model_copy(update={"enabled": True})
    refs = (args.reference_slots, args.device_mapping, args.reference_id, args.reference_version)
    if any(refs) and not all(refs):
        raise ValueError("Reference slots, mapping, ID and version must be supplied together")
    options = {"orientations": read_json(args.orientations) if args.orientations else None,
               "reference_model": load_terminal_slot_model(args.reference_slots) if args.reference_slots else None,
               "device_mapping": read_json(args.device_mapping) if args.device_mapping else None,
               "expected_reference": (args.reference_id, args.reference_version) if args.reference_slots else None,
               "spatial_config": args.spatial_config}
    return p, s, cfg, options


async def _live(plan, p, s, image):
    from inspection_engine.abby_client import AbbyClient
    from inspection_engine.config import load_settings

    settings = load_settings()
    async with AbbyClient(settings) as client:
        return await execute_plan(plan, p, s, image, client, secrets=settings.secrets())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="panelsight-adaptive", description="Phase 3 adaptive verification")
    sub = parser.add_subparsers(dest="command", required=True)
    _planning_args(sub.add_parser("plan"))
    verify = sub.add_parser("verify")
    _planning_args(verify)
    verify.add_argument("--allow-live", action="store_true", help="Authorize sending selected ROIs to ABBY")
    replay = sub.add_parser("reconcile")
    for arg in ("plan", "perception", "spatial", "findings"):
        replay.add_argument(arg)
    replay.add_argument("--out", required=True)
    diag = sub.add_parser("diagnostics")
    diag.add_argument("evidence")
    ev = sub.add_parser("evaluate")
    for arg in ("truth", "perception", "spatial", "evidence"):
        ev.add_argument(arg)
    ev.add_argument("--iou", type=float, default=.5)
    args = parser.parse_args(argv)
    try:
        if args.command in ("plan", "verify", "reconcile") and Path(args.out).exists():
            raise FileExistsError("Output already exists")
        if args.command in ("plan", "verify"):
            p, s, cfg, options = _inputs(args)
            plan = build_plan(p, s, args.image, cfg, **options)
            plan.require_integrity()
            if args.command == "plan":
                write_json_new(args.out, plan.model_dump(mode="json"))
            else:
                if plan.batches and not args.allow_live:
                    raise ValueError("Live verification requires --allow-live")
                if plan.batches:
                    evidence = asyncio.run(_live(plan, p, s, args.image))
                else:
                    evidence = asyncio.run(execute_plan(plan, p, s, args.image, None))
                save_evidence(evidence, args.out)
        elif args.command == "reconcile":
            plan = load_plan(args.plan)
            p = read_json(args.perception, limit=MAX_PERCEPTION_BYTES)
            s = load_spatial_evidence(args.spatial)
            findings = Findings.model_validate(read_json(args.findings)).findings
            if len({f.obs_id for f in findings}) != len(findings):
                raise ValueError("Duplicate finding IDs")
            decisions = reconcile(plan, p, s, {f.obs_id: f for f in findings})
            write_json_new(args.out, [d.model_dump(mode="json") for d in decisions])
        elif args.command == "diagnostics":
            print(json.dumps(diagnostics(load_evidence(args.evidence)), indent=2))
        else:
            truth = VerificationTruth.model_validate(read_json(args.truth))
            p = read_json(args.perception, limit=MAX_PERCEPTION_BYTES)
            s = load_spatial_evidence(args.spatial)
            print(json.dumps(evaluate(truth, p, s, load_evidence(args.evidence), iou=args.iou), indent=2))
        return 0
    except (ValueError, TypeError, OSError, ValidationError, SpatialError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
