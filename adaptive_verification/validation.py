"""Validation artifacts for the existing Phase 1–3 orchestration path.

Nothing here writes production records. Raw provider text has already been
redacted by AdvancedInspectionEngine before it reaches this module.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from inspection_engine import AdvancedInspectionOptions
from inspection_engine.coordinates import ai_to_pixels, pixels_to_ai, validate_ai_box
from inspection_engine.image_processing import load_image
from inspection_engine.v2_evaluation import evaluate_v2, operational_metrics
from inspection_engine.validation import parse_model_json
from inspection_engine.exceptions import ResponseParseError
from inspection_engine.evaluation import match_boxes

from .engine import AdaptiveInspectionEngine
from .completeness import plan_review_regions
from .inspection_summary import (
    SummaryConfig, build_inspection_summary, evaluation_perception, exclusion_report, summary_png,
)
from .schemas import AdaptiveConfig


def _raw_items(data):
    devices = data.get("devices")
    devices = devices if isinstance(devices, list) else []
    ferrules = []
    for i, device in enumerate(devices):
        if not isinstance(device, dict):
            continue
        for row in ("upper", "lower", "unassigned"):
            items = device.get(row)
            if isinstance(items, list):
                ferrules.extend((f"devices[{i}].{row}[{j}]", item) for j, item in enumerate(items))
    items = data.get("unassigned")
    if isinstance(items, list):
        ferrules.extend((f"unassigned[{i}]", item) for i, item in enumerate(items)
                        if isinstance(item, dict) and item.get("kind") == "ferrule")
    return devices, ferrules


def _truth_stages(truth, perception, raw_devices, raw_ferrules, spatial, verification, summary=None):
    if not perception.image:
        return []
    width, height = perception.image.original_width, perception.image.original_height

    def raw_box(item):
        if not isinstance(item, dict):
            return None
        box, flags = validate_ai_box(item.get("box"), tolerance=0)
        return ai_to_pixels(box, width, height) if box and not flags else None

    def match(expected, candidates):
        valid = [(key, box) for key, box in candidates if box]
        return {i: valid[j][0] for i, j, _ in match_boxes(expected, [b for _, b in valid], .5)}

    raw_d = match([d.box for d in truth.devices],
                  [(f"devices[{i}]", raw_box(d)) for i, d in enumerate(raw_devices)])
    canonical = [*perception.devices, *perception.partial_devices]
    canon_d = match([d.box for d in truth.devices], [(d.obs_id, d.device.box_px) for d in canonical])
    raw_f = match([f.box for f in truth.ferrules], [(path, raw_box(f)) for path, f in raw_ferrules])
    canon_f = match([f.box for f in truth.ferrules],
                    [(o.obs_id, o.box_px) for o in perception.observations() if o.kind == "ferrule"])
    partial = {d.obs_id for d in perception.partial_devices}
    spatial_by_id = {a.obs_id: a.status.value for a in spatial.associations} if spatial else {}
    decisions = {d.obs_id: d.outcome for d in verification.decisions} if verification else {}
    excluded = {o.obs_id for o in summary.excluded_observations} if summary else set()
    unassigned = {o.obs_id for o in summary.unassigned_observations} if summary else set()
    result = []
    for kind, items, raw, normalized in (("device", truth.devices, raw_d, canon_d),
                                         ("ferrule", truth.ferrules, raw_f, canon_f)):
        for i, item in enumerate(items):
            obs_id = normalized.get(i)
            loss_stage = None
            if obs_id is None:
                loss_stage = "primary_box_unmatched" if i not in raw else "normalization"
            elif obs_id in partial:
                loss_stage = "visibility_filter"
            elif obs_id in excluded:
                loss_stage = "exclusion"
            elif obs_id in unassigned:
                loss_stage = "association_review"
            elif decisions.get(obs_id) in ("conflict", "failed", "unresolved"):
                loss_stage = "verification_review"
            result.append({"kind": kind, "truth_index": i, "truth_key": getattr(item, "key", None),
                           "raw_box_match": raw.get(i), "canonical_match": obs_id,
                           "visibility_filtered": obs_id in partial,
                           "spatial_status": spatial_by_id.get(obs_id),
                           "verification_outcome": decisions.get(obs_id), "possible_loss_stage": loss_stage})
    return result


def _exclusion_truth(truth, summary):
    if truth is None or summary is None:
        return None
    ferrules = [o for o in summary.excluded_observations if o.kind == "ferrule" and o.box_px]
    matches = match_boxes([f.box for f in truth.ferrules], [o.box_px for o in ferrules], .5)
    return {
        "iou_threshold": .5,
        "excluded_observations": len(summary.excluded_observations),
        "excluded_ferrules_matching_truth": len(matches),
        "matching_observation_ids": [ferrules[j].obs_id for _, j, _ in matches],
        "device_label_exclusions_without_label_boxes_in_truth": sum(
            o.kind == "device_label" for o in summary.excluded_observations),
    }


def diagnose(perception, spatial=None, verification=None, *, annotation_ok=False, truth=None, summary=None):
    """Describe stage evidence without treating an absent overlay as a missed inference."""
    raw = perception.raw_provider_evidence
    data = {}
    if raw.parsed and raw.text:
        try:
            data, _ = parse_model_json(raw.text)
        except ResponseParseError:
            pass
    raw_devices, raw_ferrules = _raw_items(data)
    devices = [*perception.devices, *perception.partial_devices]
    observations = perception.observations()
    ferrules = [o for o in observations if o.kind == "ferrule"]
    by_path = {d.source_path: d for d in devices}
    device_stages = []
    for i, raw_device in enumerate(raw_devices):
        path = f"devices[{i}]"
        device = by_path.get(path)
        device_stages.append({
            "source_path": path,
            "raw_label": (raw_device.get("label") or {}).get("text")
                if isinstance(raw_device, dict) and isinstance(raw_device.get("label"), dict) else None,
            "canonical_id": device.obs_id if device else None,
            "visibility_filtered": bool(device and device in perception.partial_devices),
            "box_valid": bool(device and device.device.box_valid),
            "issues": [issue.code.value for issue in perception.issues if issue.source_path == path
                       or (issue.source_path or "").startswith(path + ".")],
        })
    canonical_paths = {o.provenance.source_path for o in ferrules}
    association_counts = {}
    if spatial:
        for a in spatial.associations:
            key = a.status.value
            association_counts[key] = association_counts.get(key, 0) + 1
    decisions = {}
    if verification:
        for d in verification.decisions:
            decisions[d.outcome] = decisions.get(d.outcome, 0) + 1
    calls = verification.calls if verification else ()
    adaptive_attempts = sum(c.attempts for c in calls) if all(c.attempts_reported for c in calls) else None
    adaptive_started = sum(c.outcome not in ("deadline", "budget") for c in calls)
    evaluated = evaluation_perception(perception, summary) if summary else perception
    accuracy = evaluate_v2([(truth, evaluated)]) if truth is not None else None
    counts = accuracy["counts"] if accuracy else {}
    detected = counts.get("device_tp", 0) + counts.get("device_fp", 0)
    result = {
        "schema_version": "panelsight.validation_findings.v1",
        "inspection_id": perception.inspection_id,
        "status": perception.status.value,
        "execution": {"engine": "AdvancedInspectionEngine", "primary_engine": "AdvancedInspectionEngine",
                      "schema_version": perception.schema_version, "prompt_version": perception.provider.prompt_version,
                      "model": perception.provider.model, "response_model": perception.provider.response_model},
        "stages": {
            "primary_inference": {"response_available": bool(raw.text), "truncated": raw.truncated,
                                  "devices_array_present": isinstance(data.get("devices"), list) if raw.parsed else None,
                                  "raw_devices": len(raw_devices) if raw.parsed else None,
                                  "raw_ferrules": len(raw_ferrules) if raw.parsed else None},
            "parsing": {"parsed": raw.parsed},
            "schema_validation": {"canonical_devices": len(devices), "valid_device_boxes":
                                  sum(d.device.box_valid for d in devices),
                                  "eligible_devices": len(perception.devices),
                                  "partial_devices": len(perception.partial_devices),
                                  "canonical_ferrules": len(ferrules),
                                  "raw_ferrule_paths_not_retained": [p for p, _ in raw_ferrules
                                                                    if p not in canonical_paths],
                                  "issues": [i.model_dump(mode="json") for i in perception.issues]},
            "visibility_filtering": {"eligible": len(perception.devices),
                                     "partial": len(perception.partial_devices)},
            "duplicate_detection": {"issues": [i.model_dump(mode="json") for i in perception.issues
                                               if "DUPLICATE" in i.code.value]},
            "spatial_association": association_counts if spatial else None,
            "verification_reconciliation": decisions if verification else None,
            "annotation": {"rendered": annotation_ok,
                           "device_boxes": sum(d.device.box_valid for d in devices) if annotation_ok else 0,
                           "observation_boxes": sum(o.box_valid for o in evaluated.observations()) if annotation_ok else 0},
        },
        "summary": ({"sha256": summary.summary_sha256, "devices": len(summary.devices),
                     "partial_devices": len(summary.partial_devices),
                     "unassigned": len(summary.unassigned_observations),
                     "excluded": len(summary.excluded_observations)} if summary else None),
        "devices": device_stages,
        "operational": {
            **operational_metrics([evaluated]),
            "primary_http_attempts": perception.metrics.api_requests,
            "adaptive_logical_calls": adaptive_started,
            "adaptive_http_attempts": adaptive_attempts,
            "abby_logical_calls": int(perception.metrics.api_requests > 0) + adaptive_started,
            "abby_http_attempts": (perception.metrics.api_requests + adaptive_attempts
                                   if adaptive_attempts is not None else None),
            "adaptive_tokens": {key: (sum(getattr(c, key) for c in calls if getattr(c, key) is not None)
                                      if any(getattr(c, key) is not None for c in calls) else None)
                                for key in ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens",
                                            "total_tokens")},
            "verification_unresolved_rate": (round(sum(d.outcome in ("conflict", "unresolved", "failed", "skipped")
                                                       for d in verification.decisions)
                                               / len(verification.decisions), 4)
                                         if verification and verification.decisions else None),
        },
        "accuracy": accuracy,
        "exclusion_truth": _exclusion_truth(truth, summary),
        "false_device_detection_rate": round(counts["device_fp"] / detected, 4) if detected else None,
        "verified_truth_stages": (_truth_stages(truth, perception, raw_devices, raw_ferrules, spatial, verification, summary)
                                  if truth is not None else None),
        "limitations": ["Raw counts describe the provider response. Absent objects require verified "
                        "ground truth to establish a detection miss.",
                        "Annotation counts describe drawable boxes. Inspect the image and frontend "
                        "separately for display defects."],
    }
    return result


@dataclass
class ValidationRun:
    inspection: object
    findings: dict
    annotation_png: bytes | None
    summary: object | None = None

    def structured(self):
        r = self.inspection
        return {"perception": r.primary.perception.model_dump(mode="json"),
                "spatial": r.spatial.model_dump(mode="json") if r.spatial else None,
                "verification": r.verification.model_dump(mode="json") if r.verification else None,
                "summary": self.summary.model_dump(mode="json") if self.summary else None,
                "exclusions": exclusion_report(self.summary) if self.summary else None, "findings": self.findings}


def run_validation(image, *, profile="auto", name=None, settings=None, client=None, truth=None, summary_config=None):
    """Run the existing engine. The caller must obtain authorization for live requests."""
    start = time.monotonic()
    engine = AdaptiveInspectionEngine(settings, config=AdaptiveConfig(enabled=True), client=client)
    summary_config = SummaryConfig.model_validate(summary_config or {})
    ignored = ()
    if summary_config.ignore_regions:
        loaded = load_image(image, settings=engine.primary.settings, name=name)
        width, height = loaded.size
        if any(r.box_px[2] > width or r.box_px[3] > height for r in summary_config.ignore_regions):
            raise ValueError("Exclusion region exceeds the crop")
        ignored = tuple(tuple(pixels_to_ai(r.box_px, width, height)) for r in summary_config.ignore_regions)
    result = engine.inspect_sync(image, AdvancedInspectionOptions(
        profile=profile, name=name, annotate=False, ignore_regions=ignored))
    perception = result.primary.perception
    annotation = summary = None
    if result.primary.original_rgb is not None and perception.image:
        summary = build_inspection_summary(perception, result.spatial, result.verification,
                                           image_metadata=perception.image, config=summary_config)
        original = result.primary.source_bytes if result.primary.source_bytes is not None else result.primary.original_rgb
        annotation = summary_png(original, summary)
    findings = diagnose(perception, result.spatial, result.verification,
                        annotation_ok=annotation is not None, truth=truth, summary=summary)
    findings["execution"].update(engine="AdaptiveInspectionEngine", mode="validation")
    findings["completeness_review_regions"] = (
        plan_review_regions(result.primary.original_rgb, perception)
        if result.primary.original_rgb is not None else [])
    findings["operational"]["processing_s"] = round(time.monotonic() - start, 6)
    return ValidationRun(result, findings, annotation, summary)
