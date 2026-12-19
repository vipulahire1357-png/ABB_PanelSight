"""Read-only queries and presentation adapters for persisted comparison reports."""
from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from django import forms
from django.db.models import Case, Count, Exists, F, IntegerField, OuterRef, TextField, Value, When
from django.db.models.functions import Cast
from pydantic import ValidationError

from comparison_engine.schemas import COMPARISON_SCHEMA_VERSION, ComparisonResult as Report
from comparison_engine.exceptions import EvidenceError
from comparison_engine.input_validation import load_image
from .comparison import MAX_METADATA_BYTES, load_inspection_evidence, validate_reference_integrity
from .projects import active_projects
from .storage import reference_path
from ..models import GoldenReference, Inspection
from ..observability import measured

PENDING = Inspection.ComparisonStatus.PENDING
STATUSES = ("FAIL", "REVIEW", "ERROR", PENDING, "PASS")
ATTENTION = ("REVIEW", "ERROR", PENDING)
_headers = OrderedDict()
_headers_lock = Lock()


class ReviewFilters(forms.Form):
    project = forms.ModelChoiceField(queryset=active_projects().none(), required=False, empty_label="Select project")
    reference = forms.ModelChoiceField(queryset=GoldenReference.objects.none(), required=False, empty_label="All device names")
    panel = forms.CharField(required=False, max_length=120, strip=False)
    status = forms.ChoiceField(required=False, choices=[("", "All statuses"), *((s, s.replace("_", " ").title()) for s in STATUSES)])
    attempts = forms.ChoiceField(required=False, choices=[("latest", "Latest attempts"), ("all", "All attempts")])

    def __init__(self, data=None, *, project=None, projects=None):
        super().__init__(data)
        self.fields["reference"].label_from_instance = lambda reference: reference.registered_name
        self.fields["project"].queryset = (projects if projects is not None else active_projects()).order_by("name", "id")
        if project:
            self.fields["reference"].queryset = GoldenReference.objects.filter(project=project).order_by("device_class", "id")


class PanelReviewFilters(forms.Form):
    """Choices are limited to inspections visible to the requesting user."""
    project = forms.ModelChoiceField(queryset=active_projects().none(), empty_label="Select project")
    panel = forms.ChoiceField(choices=(), label="Panel ID")
    reference = forms.ModelChoiceField(queryset=GoldenReference.objects.none(), required=False,
                                       empty_label="All device names")

    def __init__(self, *args, projects, project=None, panel="", inspections=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["project"].queryset = projects.order_by("name", "id")
        self.fields["reference"].label_from_instance = lambda ref: ref.registered_name
        panels = []
        if project and inspections is not None:
            panels = list(inspections.order_by("panel_id").values_list("panel_id", flat=True).distinct())
            if panel in panels:
                self.fields["reference"].queryset = GoldenReference.objects.filter(
                    project=project, id__in=inspections.filter(panel_id=panel).values("golden_reference_id")
                ).order_by("device_class", "id")
        self.fields["panel"].choices = [("", "Select panel"), *((p, p) for p in panels)]


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _parse_report(raw: str, expected_hash: str):
    try:
        if len(raw.encode("utf-8")) > MAX_METADATA_BYTES:
            return None
        report = Report.model_validate_json(raw)
        if _digest((report.to_json() + "\n").encode("utf-8")) != expected_hash:
            return None
        return report
    except (ValueError, TypeError, IndexError, OverflowError, ValidationError, RecursionError):
        return None


def _cached_header(raw: str, expected_hash: str):
    # Retain compact headers only, without keeping report payloads in the cache.
    key = (_digest(raw.encode("utf-8")), expected_hash)
    with _headers_lock:
        if key in _headers:
            _headers.move_to_end(key)
            return _headers[key]
    header = _header(_parse_report(raw, expected_hash))
    with _headers_lock:
        _headers[key] = header
        _headers.move_to_end(key)
        while len(_headers) > 4096:
            _headers.popitem(last=False)
    return header


def _header(report):
    if report is None:
        return None
    return {
        "comparison_id": report.comparison_id, "inspection_id": report.inspection_id,
        "reference_id": report.golden_reference_id, "project_id": report.project_id,
        "panel_id": report.panel_id, "device_class": report.device_class, "attempt": report.attempt_number,
        "status": report.status.value, "schema": report.schema_version, "fingerprint": report.fingerprint,
        "revision": report.revision, "algorithm": report.algorithm_version, "config": report.config_digest,
        "config_version": report.config_version, "reference_version": report.reference_version,
        "reference_metadata": report.evidence.reference_metadata_sha256,
        "reference_image": report.evidence.reference_image_sha256,
        "reference_evidence": report.evidence.reference_evidence_sha256,
        "inspection_evidence": report.evidence.inspection_evidence_sha256,
        "verified": (report.evidence.reference_metadata_digest_verified and report.evidence.reference_image_verified
                     and report.evidence.inspection_image_verified),
        "defects": report.summary.defects, "reviews": report.summary.review_issues,
    }


def _file_digest(path: Path):
    # File timestamps can be restored after modification, including on Windows.
    if path.stat().st_size > MAX_METADATA_BYTES:
        return None
    try:
        with open(path, "rb") as stream:
            raw = stream.read(MAX_METADATA_BYTES + 1)
        return _digest(raw) if len(raw) <= MAX_METADATA_BYTES else None
    except OSError:
        return None


def _report_file_valid(project_name, folder_id, device_class, reference_id, inspection_id, relative, expected_hash, status):
    if not relative:
        return status == "ERROR"  # An ERROR can be published in the database without a file.
    try:
        root = reference_path(project_name, str(folder_id), device_class, str(reference_id)).resolve()
        rel = Path(relative)
        path = (root / rel).resolve()
        expected_dir = (root / "Comparisons" / str(inspection_id)).resolve()
        if rel.is_absolute() or expected_dir not in path.parents or root not in path.parents or not path.is_file():
            return False
        return _file_digest(path) == expected_hash
    except (OSError, ValueError, TypeError, RuntimeError):
        return False


def _matches(header, *, inspection_id, reference_id, project_id, panel_id, device_class, attempt,
             record_id, record_reference, record_inspection, status, schema, fingerprint, revision, algorithm, config,
             config_version, reference_version, reference_metadata, reference_image, reference_evidence, inspection_evidence):
    return bool(header and
                header["comparison_id"] == str(record_id) and
                header["inspection_id"] == str(inspection_id) == str(record_inspection) and
                header["reference_id"] == str(reference_id) == str(record_reference) and
                header["project_id"] == str(project_id) and header["panel_id"] == panel_id and
                header["device_class"] == device_class and header["attempt"] == attempt and
                header["status"] == status and header["schema"] == schema == COMPARISON_SCHEMA_VERSION and
                header["fingerprint"] == fingerprint and header["revision"] == revision and
                header["algorithm"] == algorithm and header["config"] == config and
                header["config_version"] == config_version and
                (header["reference_evidence"] or "") == reference_evidence and
                (header["inspection_evidence"] or "") == inspection_evidence and
                (status == "ERROR" or (header["verified"] and header["reference_version"] == reference_version and
                 header["reference_metadata"] == reference_metadata and header["reference_image"] == reference_image)))


def _current_headers(query):
    """Validate only current reports, streaming lightweight rows before status filtering."""
    rows = query.annotate(payload=Cast("current_comparison__result", output_field=TextField())).values(
        "id", "panel_id", "attempt_number", "comparison_status", "current_comparison_id",
        "golden_reference_id", "golden_reference__device_class", "golden_reference__project_id",
        "reference_metadata_sha256", "reference_image_sha256", "source_draft__reference_version",
        "golden_reference__project__name", "golden_reference__project__folder_id",
        "current_comparison__inspection_id", "current_comparison__golden_reference_id",
        "current_comparison__status", "current_comparison__schema_version", "current_comparison__fingerprint",
        "current_comparison__revision", "current_comparison__algorithm_version", "current_comparison__config_digest",
        "current_comparison__config_version",
        "current_comparison__reference_evidence_sha256", "current_comparison__inspection_evidence_sha256",
        "current_comparison__result_sha256", "current_comparison__result_path", "payload",
    )
    headers, invalid = {}, []
    for row in rows.iterator(chunk_size=100):
        key, record_id, status = row["id"], row["current_comparison_id"], row["comparison_status"]
        if not record_id:
            if status != PENDING:
                invalid.append(key)
            continue
        raw, checksum = row["payload"], row["current_comparison__result_sha256"]
        header = (_cached_header(raw, checksum) if raw and len(raw) <= 262144 else
                  _header(_parse_report(raw, checksum)) if raw else None)
        valid = status == row["current_comparison__status"] and _matches(
            header, inspection_id=key, reference_id=row["golden_reference_id"],
            project_id=row["golden_reference__project_id"], panel_id=row["panel_id"],
            device_class=row["golden_reference__device_class"], attempt=row["attempt_number"],
            record_id=record_id, record_reference=row["current_comparison__golden_reference_id"],
            record_inspection=row["current_comparison__inspection_id"], status=row["current_comparison__status"],
            schema=row["current_comparison__schema_version"], fingerprint=row["current_comparison__fingerprint"],
            revision=row["current_comparison__revision"], algorithm=row["current_comparison__algorithm_version"],
            config=row["current_comparison__config_digest"], config_version=row["current_comparison__config_version"],
            reference_version=row["source_draft__reference_version"], reference_metadata=row["reference_metadata_sha256"],
            reference_image=row["reference_image_sha256"], reference_evidence=row["current_comparison__reference_evidence_sha256"],
            inspection_evidence=row["current_comparison__inspection_evidence_sha256"])
        if valid:
            valid = _report_file_valid(row["golden_reference__project__name"], row["golden_reference__project__folder_id"],
                                       row["golden_reference__device_class"], row["golden_reference_id"], key,
                                       row["current_comparison__result_path"], checksum, status)
        if valid:
            headers[key] = header
        else:
            invalid.append(key)
    return headers, invalid


def inspection_scope(project, owner=None):
    from django.db.models import Q
    if not project:
        return Inspection.objects.none()
    query = Inspection.objects.filter(golden_reference__project=project)
    if owner is not None:
        query = query.filter(Q(panel_batch__created_by=owner) | Q(panel_batch__isnull=True, submitted_by=owner))
    return query


@measured("results_listing")
def result_listing(project, reference=None, panel="", status="", attempts="latest", *, panel_owner=None, exact_panel=False):
    query = inspection_scope(project, panel_owner)
    if not project:
        return query, {"total": 0, "failed": 0, "attention": 0, "passed": 0}, {}
    if reference:
        query = query.filter(golden_reference=reference)
    if panel:
        query = query.filter(**({"panel_id": panel} if exact_panel else {"panel_id__icontains": panel}))
    if attempts != "all":
        newer = Inspection.objects.filter(golden_reference_id=OuterRef("golden_reference_id"),
                                          panel_id=OuterRef("panel_id"), attempt_number__gt=OuterRef("attempt_number"))
        if panel_owner is not None:
            from django.db.models import Q
            newer = newer.filter(Q(panel_batch__created_by=panel_owner) |
                                 Q(panel_batch__isnull=True, submitted_by=panel_owner))
        query = query.annotate(has_newer=Exists(newer)).filter(has_newer=False)
    # Pending rows have no report to verify. Preserve checks for inconsistent pointers.
    headers, invalid = _current_headers(query.exclude(current_comparison_id__isnull=True, comparison_status=PENDING))
    query = query.annotate(effective_status=Case(When(pk__in=invalid, then=Value("ERROR")),
                                                default=F("comparison_status")))
    if status:
        query = query.filter(effective_status=status)
    counts = {row["effective_status"]: row["count"] for row in
              query.order_by().values("effective_status").annotate(count=Count("id"))}
    summary = {"total": sum(counts.values()), "failed": counts.get("FAIL", 0),
               "attention": sum(counts.get(s, 0) for s in ATTENTION), "passed": counts.get("PASS", 0)}
    priority = Case(When(effective_status="FAIL", then=Value(0)), When(effective_status="REVIEW", then=Value(1)),
                    When(effective_status__in=("ERROR", PENDING), then=Value(2)), default=Value(3),
                    output_field=IntegerField())
    query = query.annotate(priority=priority).select_related("golden_reference__project", "panel_batch").defer(
        "metadata", "original_perception", "perception", "corrections", "crop_box",
        "golden_reference__metadata", "golden_reference__original_metadata",
        "golden_reference__corrections", "golden_reference__crop_box"
    ).order_by("priority", "-submitted_at", "-id")
    return query, summary, headers


def load_report(inspection, record, *, current=False, verify_file=True):
    """Validate a selected revision without changing the current pointer or files."""
    if record is None:
        return None, "No comparison result is available."
    raw = json.dumps(record.result, ensure_ascii=True)
    report = _parse_report(raw, record.result_sha256)
    header = _header(report)
    valid = _matches(header, inspection_id=inspection.id, reference_id=inspection.golden_reference_id,
                     project_id=inspection.project.id, panel_id=inspection.panel_id, device_class=inspection.device_class,
                     attempt=inspection.attempt_number, record_id=record.id, record_reference=record.golden_reference_id,
                     record_inspection=record.inspection_id, status=record.status, schema=record.schema_version,
                     fingerprint=record.fingerprint, revision=record.revision, algorithm=record.algorithm_version,
                     config=record.config_digest, config_version=record.config_version,
                     reference_version=inspection.source_draft.reference_version,
                     reference_metadata=inspection.reference_metadata_sha256, reference_image=inspection.reference_image_sha256,
                     reference_evidence=record.reference_evidence_sha256, inspection_evidence=record.inspection_evidence_sha256)
    if current and inspection.comparison_status != record.status:
        valid = False
    if not record.result_path and record.status != "ERROR":
        valid = False
    if valid and verify_file:
        valid = _report_file_valid(inspection.project.name, inspection.project.folder_id, inspection.device_class,
                                   inspection.golden_reference_id, inspection.id, record.result_path, record.result_sha256, record.status)
    return (report, None) if valid else (None, "The stored comparison report is unavailable or inconsistent.")


@dataclass
class ReviewImage:
    data: bytes
    width: int
    height: int

    @property
    def content_type(self):
        if self.data.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if self.data.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if self.data.startswith(b"RIFF") and self.data[8:12] == b"WEBP":
            return "image/webp"
        if self.data.startswith(b"BM"):
            return "image/bmp"
        return "image/tiff"  # The validated image loader also accepts TIFF.


def review_images(inspection, report=None, *, roles=("reference", "inspection")):
    """Validate canonical evidence and report bindings before exposing image bytes."""
    images, problems = {}, {}
    try:
        ref = validate_reference_integrity(inspection.golden_reference)
    except (EvidenceError, OSError, ValueError, TypeError, AttributeError, KeyError, RuntimeError):
        if "reference" in roles:
            problems["reference"] = "Golden Reference evidence is unavailable or failed integrity checks."
        if "inspection" in roles:
            problems["inspection"] = "Inspection evidence cannot be verified against its reference."
        return images, problems
    if "reference" in roles:
        try:
            image_sha = ref.metadata.get("image_hashes", {}).get("canonical_sha256")
            if report and ((report.evidence.reference_metadata_sha256 and report.evidence.reference_metadata_sha256 != ref.metadata_sha256)
                           or (report.evidence.reference_image_sha256 and report.evidence.reference_image_sha256 != image_sha)):
                raise ValueError
            image = load_image(ref.image_bytes, role="reference")
            info = (ref.metadata.get("perception") or {}).get("image") or {}
            if (image.width, image.height) != (info.get("original_width"), info.get("original_height")):
                raise ValueError
            images["reference"] = ReviewImage(ref.image_bytes, image.width, image.height)
        except (EvidenceError, ValueError, TypeError, AttributeError, KeyError):
            problems["reference"] = "Golden Reference image does not match the stored comparison."
    if "inspection" not in roles:
        return images, problems
    try:
        evidence = load_inspection_evidence(inspection, ref)
        if report and ((report.evidence.inspection_metadata_sha256 and report.evidence.inspection_metadata_sha256 != _digest(evidence.metadata_bytes))
                       or (report.evidence.inspection_image_sha256 and report.evidence.inspection_image_sha256 != _digest(evidence.image_bytes))):
            raise ValueError
        image = load_image(evidence.image_bytes, role="inspection")
        info = (inspection.perception or {}).get("image") or {}
        if (image.width, image.height) != (info.get("original_width"), info.get("original_height")):
            raise ValueError
        images["inspection"] = ReviewImage(evidence.image_bytes, image.width, image.height)
    except (EvidenceError, OSError, ValueError, TypeError, AttributeError, KeyError, RuntimeError):
        problems["inspection"] = "Inspection evidence is unavailable or failed integrity checks."
    return images, problems
