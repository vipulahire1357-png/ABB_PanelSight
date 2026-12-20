"""Deterministic, source-bound inspection summaries and OpenCV overlays."""
from __future__ import annotations

import html
from typing import Literal

import cv2
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from inspection_engine.annotation import (
    COLOR_ATTENTION, COLOR_DEVICE, COLOR_DEVICE_ID, COLOR_OK, _Style, ascii_label, draw_box,
)
from inspection_engine.schemas import ImageInfo
from inspection_engine.v2_schemas import PerceptionV2
from spatial_engine.images import load_bound_image
from spatial_engine.schemas import ACCEPTED_STATUSES, sha256_json
from spatial_engine.engine import coerce_perception, require_spatial_integrity, source_ref

from .reconcile import validate_plan_source

PixelBox = tuple[StrictInt, StrictInt, StrictInt, StrictInt]
TargetKind = Literal["device_label", "ferrule"]


class SummaryModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


def _area(b):
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def _overlap(a, b):
    return _area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


class ExclusionRegion(SummaryModel):
    name: str = Field(min_length=1, max_length=120)
    box_px: PixelBox
    reason: str = Field(min_length=1, max_length=500)
    kind: Literal["rail_strip", "non_target_label", "other"] = "other"
    targets: tuple[TargetKind, ...] = ("device_label", "ferrule")
    device_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def valid(self):
        if min(self.box_px) < 0 or not _area(self.box_px) or not self.targets:
            raise ValueError("Invalid exclusion region")
        if len(set(self.targets)) != len(self.targets):
            raise ValueError("Duplicate exclusion targets")
        return self


class SummaryConfig(SummaryModel):
    ignore_regions: tuple[ExclusionRegion, ...] = ()
    exclude_overlap: float = Field(.85, gt=0, le=1)
    review_overlap: float = Field(.1, gt=0, le=1)

    @model_validator(mode="after")
    def valid(self):
        if self.review_overlap > self.exclude_overlap:
            raise ValueError("Review overlap exceeds exclusion overlap")
        if len({r.name for r in self.ignore_regions}) != len(self.ignore_regions):
            raise ValueError("Duplicate exclusion region names")
        return self


class ExclusionDecision(SummaryModel):
    obs_id: str
    region: str
    reason: str
    overlap: float = Field(ge=0, le=1)
    rule: Literal["contained_unassociated", "ambiguous_overlap", "supported_observation"]
    disposition: Literal["excluded", "review"]


class SummaryObservation(SummaryModel):
    obs_id: str
    kind: TargetKind
    box_px: PixelBox | None
    original_ocr: str | None
    verified_ocr: str | None
    effective_ocr: str | None
    status: str
    label_visibility: str | None = None
    expected_area: str | None = None
    parent_device_id: str | None = None
    row: Literal["upper", "lower", "unassigned"] | None = None
    association_status: str
    uncertainty_reasons: tuple[str, ...] = ()


class SummaryDevice(SummaryModel):
    obs_id: str
    device_type: str
    registered_device_name: str | None
    device_box_px: PixelBox | None
    visibility: str
    estimated_visibility: float | None
    detection_status: Literal["eligible", "partial"]
    device_id_label: SummaryObservation | None
    upper: tuple[SummaryObservation, ...]
    lower: tuple[SummaryObservation, ...]
    row_visibility: dict[str, str]
    flags: tuple[str, ...]


class InspectionSummary(SummaryModel):
    schema_version: Literal["panelsight.inspection_summary.v1"] = "panelsight.inspection_summary.v1"
    inspection_id: str
    image_name: str
    image_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    image_width: int = Field(gt=0)
    image_height: int = Field(gt=0)
    perception_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    spatial_sha256: str | None = None
    spatial_record_sha256: str | None = None
    verification_sha256: str | None = None
    config: SummaryConfig
    devices: tuple[SummaryDevice, ...]
    partial_devices: tuple[SummaryDevice, ...]
    unassigned_observations: tuple[SummaryObservation, ...]
    excluded_observations: tuple[SummaryObservation, ...]
    exclusion_decisions: tuple[ExclusionDecision, ...]
    issues: tuple[str, ...]
    api_http_attempts: int | None
    logical_completions: int
    metrics: dict
    summary_sha256: str = ""

    def digest(self):
        return sha256_json(self.model_dump(mode="json", exclude={"summary_sha256"}))

    def require_integrity(self):
        if self.summary_sha256 != self.digest():
            raise ValueError("Inspection summary integrity mismatch")

    @property
    def image_sha256_for_binding(self):
        return self.image_sha256


def _validated_sources(perception, spatial, verification, image_metadata):
    p = coerce_perception(perception)
    if p.image is None:
        raise ValueError("A source image identity is required")
    image = ImageInfo.model_validate(image_metadata)
    if (image.sha256, image.original_width, image.original_height, image.name) != (
            p.image.sha256, p.image.original_width, p.image.original_height, p.image.name):
        raise ValueError("Image metadata does not match perception")
    if not image.sha256 or len(image.sha256) != 64 or min(image.original_width, image.original_height) < 1:
        raise ValueError("Invalid source image identity")
    s = require_spatial_integrity(spatial) if spatial is not None else None
    if s is not None and s.source != source_ref(p):
        raise ValueError("Spatial evidence does not match perception")
    if s is not None:
        devices = {d.obs_id: d for d in [*p.devices, *p.partial_devices]}
        ferrules = {o.obs_id: o for o in p.observations() if o.kind == "ferrule"}
        if ({f.device_obs_id for f in s.frames} != set(devices)
                or any(f.box_px != devices[f.device_obs_id].device.box_px for f in s.frames)
                or {a.obs_id for a in s.associations} != set(ferrules)
                or any(a.ferrule_box_px != ferrules[a.obs_id].box_px for a in s.associations)):
            raise ValueError("Spatial observations do not match perception")
    v = verification
    if v is not None:
        from .schemas import VerificationEvidence
        v = VerificationEvidence.model_validate(v.model_dump(mode="json"))
        v.require_integrity()
        if s is None:
            raise ValueError("Verification requires spatial evidence")
        validate_plan_source(v.plan, p, s)
    for d in [*p.devices, *p.partial_devices]:
        for item in [d.device, *d.observations()]:
            if item.box_px and not (0 <= item.box_px[0] < item.box_px[2] <= image.original_width
                                    and 0 <= item.box_px[1] < item.box_px[3] <= image.original_height):
                raise ValueError("Observation box is outside the source image")
    return p, s, v


def build_inspection_summary(perception, spatial=None, verification=None, *, image_metadata, config=None):
    """Build a review summary without changing any source evidence."""
    p, s, v = _validated_sources(perception, spatial, verification, image_metadata)
    cfg = SummaryConfig.model_validate(config or {})
    w, h = p.image.original_width, p.image.original_height
    all_devices = [*p.devices, *p.partial_devices]
    by_device = {d.obs_id: d for d in all_devices}
    for region in cfg.ignore_regions:
        if region.box_px[2] > w or region.box_px[3] > h or set(region.device_ids) - set(by_device):
            raise ValueError("Exclusion region exceeds image or references an unknown device")
    associations = {a.obs_id: a for a in s.associations} if s else {}
    decisions = {d.obs_id: d for d in v.decisions} if v else {}
    excluded, audit = [], []

    def convert(o, parent=None, row=None, association="unassigned", reasons=()):
        a = associations.get(o.obs_id)
        if a:
            association = a.status.value
            parent = a.selected_parent_device_id if a.status in ACCEPTED_STATUSES else None
            row = a.selected_row if parent else "unassigned"
            reasons = (*reasons, *(r.value if hasattr(r, "value") else str(r) for r in a.reasons))
        decision = decisions.get(o.obs_id)
        verified = None
        conflict = False
        ocr_review = False
        if decision:
            task_name = "device_label" if o.kind == "device_label" else "ferrule_ocr"
            task = next((t for t in decision.tasks if t.task == task_name), None)
            conflict = bool(task and task.outcome == "conflict")
            ocr_review = bool(task and task.review_required)
            f = decision.finding
            if (task and task.outcome in ("confirmed", "resolved") and not task.review_required
                    and task.source_box_px and f and f.ocr_status == "ok" and f.text
                    and (o.kind != "device_label" or f.visibility == "readable")):
                verified = f.text
            if task and task.review_required:
                reasons = (*reasons, "verification:" + task.reason)
        effective = verified if verified is not None else (
            o.text if o.status == "ok" and not conflict and not ocr_review else None)
        reasons = tuple(dict.fromkeys((*reasons, *(i.value for i in o.issues),
                                       *(("ocr_conflict",) if conflict else ()))))
        item = SummaryObservation(obs_id=o.obs_id, kind=o.kind, box_px=tuple(o.box_px) if o.box_px else None,
            original_ocr=o.text, verified_ocr=verified, effective_ocr=effective, status=o.status,
            label_visibility=o.label_visibility, expected_area=o.expected_area, parent_device_id=parent,
            row=row, association_status=association, uncertainty_reasons=reasons)
        if item.box_px:
            matches = []
            scope = parent or o.parent_device_id or o.candidate_parent_device_id
            for region in cfg.ignore_regions:
                if o.kind not in region.targets or (region.device_ids and scope not in region.device_ids):
                    continue
                fraction = _overlap(item.box_px, region.box_px) / _area(item.box_px)
                if fraction >= cfg.review_overlap:
                    matches.append((fraction, region))
            if matches:
                fraction, region = sorted(matches, key=lambda x: (-x[0], x[1].name))[0]
                # A physically associated ferrule or a label on its body needs review.
                protected = bool(parent or o.parent_device_id or o.candidate_parent_device_id)
                if o.kind == "device_label" and scope in by_device:
                    body = by_device[scope].device.box_px
                    protected = bool(body and _overlap(item.box_px, body) / _area(item.box_px) >= .5)
                drop = fraction >= cfg.exclude_overlap and not protected
                rule = ("contained_unassociated" if drop else
                        "supported_observation" if protected else "ambiguous_overlap")
                audit.append(ExclusionDecision(obs_id=o.obs_id, region=region.name, reason=region.reason,
                    overlap=round(fraction, 6), rule=rule, disposition="excluded" if drop else "review"))
                if drop:
                    excluded.append(item)
                    return None
                item = item.model_copy(update={"uncertainty_reasons": (*item.uncertainty_reasons, "exclusion_overlap")})
        return item

    labels, rows, unassigned = {}, {d.obs_id: {"upper": [], "lower": []} for d in all_devices}, []
    for d in all_devices:
        labels[d.obs_id] = convert(d.device_id, d.obs_id, association="device_label")
    ferrules = [o for d in all_devices for o in [*d.upper, *d.lower, *d.unassigned]]
    ferrules += list(p.unassigned)
    for o in ferrules:
        parent = o.parent_device_id if o.association == "provider_observed" else None
        row = o.row if parent and o.row in ("upper", "lower") else "unassigned"
        association = "provider_observed" if parent else "unassigned"
        item = convert(o, parent, row, association)
        if item is None:
            continue
        if item.parent_device_id in rows and item.row in ("upper", "lower"):
            rows[item.parent_device_id][item.row].append(item)
        else:
            unassigned.append(item)

    def device_record(d, status):
        def ordered(items):
            return tuple(sorted(items, key=lambda o: (o.box_px[0] if o.box_px else w + 1, o.obs_id)))
        return SummaryDevice(obs_id=d.obs_id, device_type=d.device_type, registered_device_name=d.registered_device_name,
            device_box_px=tuple(d.device.box_px) if d.device.box_px else None, visibility=d.visibility.status,
            estimated_visibility=d.visibility.estimated_fraction, detection_status=status,
            device_id_label=labels[d.obs_id], upper=ordered(rows[d.obs_id]["upper"]),
            lower=ordered(rows[d.obs_id]["lower"]), row_visibility=d.rows.model_dump(),
            flags=tuple(i.value for i in d.issues))

    calls = v.calls if v else ()
    http = p.metrics.api_requests + sum(c.attempts for c in calls) if all(c.attempts_reported for c in calls) else None
    data = InspectionSummary(inspection_id=p.inspection_id, image_name=p.image.name, image_sha256=p.image.sha256,
        image_width=w, image_height=h, perception_sha256=source_ref(p).perception_sha256,
        spatial_sha256=s.spatial_sha256 if s else None, verification_sha256=v.evidence_sha256 if v else None,
        spatial_record_sha256=s.record_sha256 if s else None,
        config=cfg, devices=tuple(device_record(d, "eligible") for d in p.devices),
        partial_devices=tuple(device_record(d, "partial") for d in p.partial_devices),
        unassigned_observations=tuple(unassigned), excluded_observations=tuple(excluded),
        exclusion_decisions=tuple(audit), issues=tuple(i.code.value for i in p.issues),
        api_http_attempts=http, logical_completions=int(p.metrics.api_requests > 0)
        + sum(c.outcome not in ("budget", "deadline") for c in calls),
        metrics={"primary": p.metrics.model_dump(mode="json"),
                 "verification": v.metrics.model_dump(mode="json") if v else None})
    return data.model_copy(update={"summary_sha256": data.digest()})


def exclusion_report(summary):
    summary.require_integrity()
    return {"schema_version": "panelsight.exclusions.v1", "summary_sha256": summary.summary_sha256,
            "perception_sha256": summary.perception_sha256, "image_sha256": summary.image_sha256,
            "regions": [r.model_dump(mode="json") for r in summary.config.ignore_regions],
            "decisions": [d.model_dump(mode="json") for d in summary.exclusion_decisions]}


def evaluation_perception(perception, summary):
    """Create a disposable evaluation view using the summary's exclusion and row decisions."""
    summary.require_integrity()
    if source_ref(perception).perception_sha256 != summary.perception_sha256:
        raise ValueError("Summary does not match perception")
    data = perception.model_dump(mode="json")
    devices = {d["obs_id"]: d for d in [*data["devices"], *data["partial_devices"]]}
    original = {o["obs_id"]: o for d in devices.values()
                for o in [*d["upper"], *d["lower"], *d["unassigned"]]}
    original.update({o["obs_id"]: o for o in data["unassigned"]})

    def apply_reading(item, obs):
        if obs.verified_ocr is not None:
            item.update(text=obs.verified_ocr, status="ok", needs_review=False)
            if obs.kind == "device_label":
                item.update(label_visibility="present", absence_evidence=False)
        elif obs.effective_ocr is None and item["status"] == "ok":
            item.update(text=None, status="ambiguous", needs_review=True)

    for d in devices.values():
        d["upper"], d["lower"], d["unassigned"] = [], [], []
    data["unassigned"] = []
    for d in (*summary.devices, *summary.partial_devices):
        if d.device_id_label is None:
            label = devices[d.obs_id]["device_id"]
            label.update(text=None, status="unavailable", box_px=None, box_ai=None, raw_box=None,
                         box_valid=False, label_visibility="uncertain", absence_evidence=False)
        else:
            apply_reading(devices[d.obs_id]["device_id"], d.device_id_label)
        for row in ("upper", "lower"):
            for obs in getattr(d, row):
                item = original[obs.obs_id]
                apply_reading(item, obs)
                item.update(parent_device_id=d.obs_id, candidate_parent_device_id=None,
                            association="provider_observed", row=row)
                devices[d.obs_id][row].append(item)
    for obs in summary.unassigned_observations:
        item = original[obs.obs_id]
        apply_reading(item, obs)
        item.update(parent_device_id=None, candidate_parent_device_id=None,
                    association="unassigned", row=obs.row if obs.kind == "ferrule" else None)
        data["unassigned"].append(item)
    return PerceptionV2.model_validate(data)


def _markdown(value):
    text = html.escape(str(value), quote=False).replace("\n", " ").replace("\r", " ")
    for char in ("\\", "|", "`", "*", "_", "[", "]"):
        text = text.replace(char, "\\" + char)
    return text


def _callout_text(value):
    """Preserve unsupported glyphs as reversible escapes for OpenCV's ASCII font."""
    if any(not 32 <= ord(c) < 127 for c in value):
        return value.encode("unicode_escape").decode("ascii")
    return ascii_label(value)


def summary_markdown(summary):
    summary.require_integrity()

    def reading(o):
        if o is None:
            return "Excluded"
        return f"{o.effective_ocr or 'Unresolved'} ({o.obs_id})"

    def row(items, visibility):
        return "; ".join(reading(o) for o in items) or f"No observations ({visibility})"

    lines = ["| Device | Device ID | Upper ferrules | Lower ferrules | Status |",
             "|---|---|---|---|---|"]
    for d in (*summary.devices, *summary.partial_devices):
        observations = [o for o in (d.device_id_label, *d.upper, *d.lower) if o]
        review = any(o.effective_ocr is None or "exclusion_overlap" in o.uncertainty_reasons
                     for o in observations)
        status = ", ".join((d.detection_status, *(('review',) if review else ()), *d.flags))
        values = (f"{d.device_type} ({d.obs_id})", reading(d.device_id_label),
                  row(d.upper, d.row_visibility["upper"]), row(d.lower, d.row_visibility["lower"]), status)
        lines.append("| " + " | ".join(_markdown(x) for x in values) + " |")
    lines.extend(("", f"Unassigned observations: {len(summary.unassigned_observations)}",
                  f"Excluded observations: {len(summary.excluded_observations)}",
                  "An empty row describes the available evidence and does not establish a missing ferrule.",
                  f"Summary SHA-256: {summary.summary_sha256}"))
    return "\n".join(lines) + "\n"


def annotate_summary(image, summary):
    """Draw the same records used by the table onto a bound image copy."""
    summary.require_integrity()
    rgb = load_bound_image(image, summary)
    img = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    h, w = img.shape[:2]
    style = _Style(w, h)
    devices = (*summary.devices, *summary.partial_devices)
    observations = [o for d in devices for o in (d.device_id_label, *d.upper, *d.lower) if o]
    observations.extend(summary.unassigned_observations)
    avoid = [o.box_px for o in (*observations, *summary.excluded_observations) if o.box_px]
    occupied, labels, overflow = [], [], []
    for d in devices:
        if d.device_box_px:
            draw_box(img, d.device_box_px, COLOR_DEVICE, style.thickness,
                     dashed=d.detection_status == "partial" or bool(d.flags))
            labels.append((d.device_box_px, f"{d.obs_id} {d.device_type}", COLOR_DEVICE, True))
    for o in observations:
        if not o.box_px:
            continue
        uncertain = (o.effective_ocr is None or o.status != "ok" and not o.verified_ocr
                     or "exclusion_overlap" in o.uncertainty_reasons
                     or (o.kind == "device_label" and not o.parent_device_id)
                     or (o.kind == "ferrule" and o.association_status not in
                         ("provider_supported", "geometry_supported", "provider_observed")))
        color = COLOR_ATTENTION if uncertain else COLOR_DEVICE_ID if o.kind == "device_label" else COLOR_OK
        draw_box(img, o.box_px, color, style.thickness, dashed=uncertain)
        labels.append((o.box_px, f"{o.obs_id} {o.effective_ocr or '?'}", color, o.row != "lower"))

    def intersects(a, b):
        return _overlap(a, b) > 0

    for box, text, color, above in labels:
        text = _callout_text(text)
        if len(text) > 120:
            overflow.extend((text[i:i + 120], color) for i in range(0, len(text), 120))
            continue
        (tw, th), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, style.font_scale, style.text_thickness)
        lw, lh = tw + 2 * style.pad, th + base + 2 * style.pad
        x0, y0, x1, y1 = box
        choices = [(x0, y0 - lh - style.gap), (x0, y1 + style.gap)]
        if not above:
            choices.reverse()
        choices += [(x1 + style.gap, y0), (x0 - lw - style.gap, y0)]
        placed = False
        for x, y in choices:
            x = min(max(x, 0), max(0, w - lw))
            rect = (x, y, x + lw, y + lh)
            if (rect[2] > w or y < 0 or rect[3] > h
                    or any(intersects(rect, other) for other in (*avoid, *occupied))):
                continue
            cv2.rectangle(img, (x, y), (x + lw - 1, y + lh - 1), color, -1)
            cv2.putText(img, text, (x + style.pad, y + style.pad + th), cv2.FONT_HERSHEY_SIMPLEX,
                        style.font_scale, (0, 0, 0), style.text_thickness, cv2.LINE_AA)
            occupied.append(rect)
            placed = True
            break
        if not placed:
            overflow.append((text, color))
    if overflow:
        sizes = [cv2.getTextSize(t, cv2.FONT_HERSHEY_SIMPLEX, style.font_scale, style.text_thickness)
                 for t, _ in overflow]
        line = max(size[0][1] + size[1] + 2 * style.pad for size in sizes)
        column = max(size[0][0] + 2 * style.pad for size in sizes)
        rows = max(1, h // line)
        columns = (len(overflow) + rows - 1) // rows
        canvas = cv2.copyMakeBorder(img, 0, max(0, line - h), 0, column * columns,
                                    cv2.BORDER_CONSTANT, value=(245, 245, 245))
        for i, ((text, color), ((_, th), _)) in enumerate(zip(overflow, sizes)):
            x = w + (i // rows) * column + style.pad
            y = (i % rows) * line
            cv2.putText(canvas, text, (x, y + style.pad + th), cv2.FONT_HERSHEY_SIMPLEX,
                        style.font_scale, color, style.text_thickness, cv2.LINE_AA)
        img = canvas
    return img


def summary_png(image, summary):
    ok, encoded = cv2.imencode(".png", annotate_summary(image, summary))
    if not ok:
        raise ValueError("Could not encode inspection annotation")
    return encoded.tobytes()
