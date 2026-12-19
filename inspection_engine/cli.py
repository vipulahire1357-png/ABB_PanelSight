"""Standalone command-line interface (no GUI windows are ever opened).

Exit codes: 0 COMPLETE / success, 3 NEEDS_REVIEW, 4 ERROR result,
2 usage or configuration error, 5 ABBY API check failed, 1 unexpected failure.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from pathlib import Path

from .config import CAPABILITIES, Settings, load_settings
from .exceptions import AbbyError, ConfigError, PanelSightError

EXIT_OK, EXIT_UNEXPECTED, EXIT_USAGE, EXIT_REVIEW, EXIT_ERROR, EXIT_API = 0, 1, 2, 3, 4, 5
STATUS_EXIT = {"COMPLETE": EXIT_OK, "NEEDS_REVIEW": EXIT_REVIEW, "ERROR": EXIT_ERROR}


def _setup_logging(settings: Settings | None, verbose: bool) -> None:
    from .redaction import install_redaction

    level = logging.DEBUG if verbose else getattr(logging, (settings.log_level if settings else "INFO").upper(), logging.INFO)
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s", force=True)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    install_redaction(settings.secrets() if settings else [])


def _print_result(res, folder: Path | None) -> None:
    p = res.perception
    dev = p.device
    print(f"Status       : {p.status.value}")
    if p.error:
        print(f"Error        : [{p.error.code}] {p.error.message}")
    if p.image:
        print(f"Image        : {p.image.name} ({p.image.original_width}x{p.image.original_height}, "
              f"sent {p.image.sent_width}x{p.image.sent_height})")
    if dev is not None or p.error is None:
        print(f"Device       : {dev.name if dev else None}")
        print(f"Device ID    : {p.device_id.text if p.device_id else None}")
        print(f"Upper        : {[o.text for o in p.upper]}")
        print(f"Lower        : {[o.text for o in p.lower]}")
        if p.unassigned:
            print(f"Unassigned   : {[o.text for o in p.unassigned]}")
    review = [i for i in p.issues if i.severity != "info"]
    if review:
        print(f"Review items : {len(review)}")
        for i in review[:15]:
            print(f"  - {i.obs_id or '-':9} {i.code}: {i.message}")
    if p.image_quality.warnings:
        print(f"Image quality: {', '.join(p.image_quality.warnings)} (provisional thresholds)")
    m = p.metrics
    print(f"Metrics      : total {m.total_s}s, primary API {m.primary_api_s}s, requests {m.api_requests}, "
          f"retries {m.retries}, tokens in/out/cached {m.input_tokens}/{m.output_tokens}/{m.cached_tokens} "
          f"({m.token_usage_source})")
    if folder is not None:
        print(f"Output       : {folder}")


def cmd_check_config(args) -> int:
    settings = load_settings(args.env_file)
    _setup_logging(settings, args.verbose)
    print("ABB PanelSight configuration (secrets hidden):")
    for k, v in settings.redacted().items():
        print(f"  {k:28} {v}")
    print("\nGateway capabilities:")
    for k, v in CAPABILITIES.items():
        print(f"  {k:28} {v}")
    problems = []
    try:
        settings.require_api_key()
    except ConfigError as exc:
        problems.append(str(exc))
    try:
        settings.tls_verify()
    except ConfigError as exc:
        problems.append(str(exc))
    if not settings.verify_ssl and settings.ca_bundle is None:
        print("\nWARNING: TLS verification is disabled (ABBY_VERIFY_SSL=false). Prefer ABBY_CA_BUNDLE.")
    if problems:
        print("\nConfiguration problems:")
        for p in problems:
            print(f"  - {p}")
        return EXIT_USAGE
    print("\nConfiguration OK.")
    return EXIT_OK


def _synthetic_image() -> tuple[bytes, str]:
    import cv2
    import numpy as np

    text = "PS-7Q4"
    img = np.full((160, 480, 3), 255, np.uint8)
    cv2.rectangle(img, (40, 30), (440, 130), (0, 0, 0), 2)
    cv2.putText(img, text, (80, 105), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (0, 0, 0), 4, cv2.LINE_AA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 95])
    return buf.tobytes(), text


def cmd_check_api(args) -> int:
    from .abby_client import AbbyClient, ImagePart
    from .prompts import API_CHECK_PROMPT, SYSTEM_PROMPT
    from .validation import parse_model_json

    settings = load_settings(args.env_file)
    _setup_logging(settings, args.verbose)
    settings.require_api_key()
    data, expected = _synthetic_image()

    async def run():
        async with AbbyClient(settings) as client:
            return await client.complete(system=SYSTEM_PROMPT, text=API_CHECK_PROMPT,
                                         images=[ImagePart(data, "image/jpeg", "api_check.jpg")],
                                         max_tokens=settings.verify_max_output_tokens,
                                         deadline=time.monotonic() + settings.total_deadline_s)

    print(f"Calling ABBY {settings.endpoint} with model {settings.model} (synthetic image, no confidential data)...")
    try:
        resp = asyncio.run(run())
    except AbbyError as exc:
        print(f"API check FAILED [{exc.code}] after {exc.attempts} attempt(s): {exc}")
        return EXIT_API
    try:
        parsed, _ = parse_model_json(resp.text)
        read = parsed.get("id")
    except PanelSightError:
        read = None
        print(f"Response was not valid JSON: {resp.text[:200]!r}")
    print(f"HTTP status        : {resp.status_code}")
    print(f"Latency            : {resp.latency_s:.2f}s (attempts {resp.attempts}, retries {resp.retries})")
    print(f"JSON mode used     : {resp.json_mode_used}")
    print(f"Finish reason      : {resp.finish_reason}")
    print(f"Model (response)   : {resp.model}")
    u = resp.usage
    print(f"Tokens in/out      : {u.input_tokens}/{u.output_tokens}  cached: {u.cached_tokens}  "
          f"reasoning: {u.reasoning_tokens}  (null = not reported)")
    print(f"Expected / read    : {expected!r} / {read!r} -> {'MATCH' if read == expected else 'MISMATCH'}")
    return EXIT_OK if read == expected else EXIT_API


def _engine(settings):
    from .engine import InspectionEngine

    settings.require_api_key()
    return InspectionEngine(settings)


def cmd_inspect(args) -> int:
    from .engine import InspectionOptions
    from .exporter import create_run_dir, export_inspection

    settings = load_settings(args.env_file)
    _setup_logging(settings, args.verbose)
    image = Path(args.image)
    if not image.is_file():
        print(f"Image not found: {image}", file=sys.stderr)
        return EXIT_USAGE
    engine = _engine(settings)
    res = engine.inspect_sync(image, InspectionOptions(verify=args.verify, device_name=args.device_name))
    run_dir = create_run_dir(Path(args.output) if args.output else settings.output_dir)
    folder = export_inspection(res, run_dir, settings)
    if args.json:
        print(json.dumps(res.to_dict(), indent=2, ensure_ascii=False))
    else:
        _print_result(res, folder)
    return STATUS_EXIT[res.status.value]


def list_images(folder: Path, recursive: bool = False) -> list[Path]:
    from .image_processing import SUPPORTED_EXTENSIONS

    pattern = "**/*" if recursive else "*"
    return sorted(p for p in folder.glob(pattern) if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS)


def cmd_batch(args) -> int:
    from .engine import InspectionOptions
    from .exporter import atomic_write_json, create_run_dir, export_inspection
    from .metrics import summarize_batch

    settings = load_settings(args.env_file)
    _setup_logging(settings, args.verbose)
    folder = Path(args.input)
    if not folder.is_dir():
        print(f"Input folder not found: {folder}", file=sys.stderr)
        return EXIT_USAGE
    images = list_images(folder, args.recursive)
    if not images:
        print(f"No supported images in {folder}", file=sys.stderr)
        return EXIT_USAGE
    engine = _engine(settings)
    run_dir = create_run_dir(Path(args.output) if args.output else settings.output_dir)
    index: list[dict] = [None] * len(images)  # type: ignore[list-item]

    def on_result(i, res):
        out = export_inspection(res, run_dir, settings)
        p = res.perception
        index[i] = {"image": images[i].name, "status": p.status.value, "folder": out.name,
                    "error": p.error.code if p.error else None}
        print(f"[{sum(x is not None for x in index)}/{len(images)}] {images[i].name}: {p.status.value}")
        res.original_rgb = res.annotated_bgr = res.source_bytes = None  # free memory

    started = time.perf_counter()
    results = engine.inspect_batch_sync(images, InspectionOptions(verify=args.verify, device_name=args.device_name), on_result)
    summary = summarize_batch([r.perception for r in results], time.perf_counter() - started)
    summary["images"] = index
    atomic_write_json(run_dir / "batch_summary.json", summary, settings.secrets())
    print(json.dumps({k: v for k, v in summary.items() if k != "images"}, indent=2))
    print(f"Output: {run_dir}")
    if summary["failed"]:
        return EXIT_ERROR
    return EXIT_REVIEW if summary["needs_review"] else EXIT_OK


def cmd_annotate(args) -> int:
    import cv2

    from .annotation import annotate_from_files
    from .exporter import atomic_write_bytes

    settings = load_settings(args.env_file, use_dotenv=args.env_file is not None or Path(".env").is_file())
    _setup_logging(settings, args.verbose)
    image, meta = Path(args.image), Path(args.metadata)
    for p in (image, meta):
        if not p.is_file():
            print(f"File not found: {p}", file=sys.stderr)
            return EXIT_USAGE
    annotated, warnings = annotate_from_files(image, meta, settings)
    for w in warnings:
        print(f"WARNING: {w}")
    if args.output:
        out = Path(args.output)
    else:
        i = 1
        while (out := meta.parent / f"annotated_regenerated_{i}.jpg").exists():
            i += 1
    ok, buf = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 95])
    atomic_write_bytes(out, buf.tobytes())
    print(f"Annotated image written: {out}")
    return EXIT_OK


def cmd_evaluate(args) -> int:
    from .evaluation import evaluate, load_pairs

    pairs, missing = load_pairs(Path(args.ground_truth), Path(args.predictions))
    if not pairs:
        print("No ground-truth files matched any predictions; no scores computed.", file=sys.stderr)
        return EXIT_USAGE
    report = evaluate(pairs, args.iou)
    report["unmatched_ground_truth"] = missing
    print(json.dumps(report, indent=2))
    if args.output:
        from .exporter import atomic_write_json

        atomic_write_json(Path(args.output), report)
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m inspection_engine", description="ABB PanelSight inspection engine")
    parser.add_argument("--env-file", default=None, help="Path to .env (default: ./.env if present)")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check-config", help="Validate configuration (no network)")
    sub.add_parser("check-api", help="Explicit live ABBY smoke test with a synthetic image")
    p = sub.add_parser("inspect", help="Inspect one cropped device image")
    p.add_argument("--device-name", help="Operator-provided device name")
    p.add_argument("--image", required=True)
    p.add_argument("--verify", action="store_true", help="Enable adaptive targeted verification")
    p.add_argument("--output", default=None)
    p.add_argument("--json", action="store_true", help="Print full metadata JSON")
    p = sub.add_parser("batch", help="Inspect all supported images in a folder")
    p.add_argument("--device-name", help="Operator-provided name for these devices")
    p.add_argument("--input", required=True)
    p.add_argument("--verify", action="store_true")
    p.add_argument("--recursive", action="store_true")
    p.add_argument("--output", default=None)
    p = sub.add_parser("annotate", help="Regenerate annotations from metadata without AI")
    p.add_argument("--image", required=True)
    p.add_argument("--metadata", required=True)
    p.add_argument("--output", default=None)
    p = sub.add_parser("evaluate", help="Benchmark predictions against ground truth")
    p.add_argument("--ground-truth", required=True)
    p.add_argument("--predictions", required=True)
    p.add_argument("--iou", type=float, default=0.5)
    p.add_argument("--output", default=None)
    return parser


COMMANDS = {"check-config": cmd_check_config, "check-api": cmd_check_api, "inspect": cmd_inspect,
            "batch": cmd_batch, "annotate": cmd_annotate, "evaluate": cmd_evaluate}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return COMMANDS[args.command](args)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except PanelSightError as exc:
        print(f"Error [{exc.code}]: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return EXIT_UNEXPECTED
    except Exception as exc:  # pragma: no cover
        logging.getLogger(__name__).exception("Unexpected failure")
        print(f"Unexpected failure: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_UNEXPECTED
