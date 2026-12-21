"""Read-only index and verified access to registered permanent evidence."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from django.conf import settings
from PIL import Image, UnidentifiedImageError

from comparison_engine.input_validation import MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS, MAX_METADATA_BYTES
from .storage import reference_path, safe_folder_name
from ..models import ComparisonResult, Inspection
from ..observability import measured
from .hierarchy import is_hierarchical

IMAGE_ROLES = ("source", "canonical", "annotated")
FOLDERS = ("images", "metadata", "comparisons")
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".bin"}
IMAGE_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp",
               "BMP": "image/bmp", "TIFF": "image/tiff"}
PREVIEW_LIMIT = 2 * 1024 * 1024


class HistoryError(Exception):
    """An evidence request cannot safely be satisfied."""

    def __init__(self, state, message):
        self.state, self.message = state, message
        super().__init__(message)


@dataclass(frozen=True)
class FileSpec:
    kind: str
    record_id: object
    role: str
    relative: str
    expected_hash: str
    record: object
    reference: object


def _invalid():
    return HistoryError("invalid", "The registered evidence location or identity is invalid.")


def _failed():
    return HistoryError("integrity", "Integrity check failed. The stored evidence has been preserved.")


def _folder(reference):
    root = Path(settings.REFERENCE_ROOT).resolve()
    project = reference.project
    expected = root / f"{safe_folder_name(project.name)}__{project.folder_id}" / f"{safe_folder_name(reference.device_class)}__{reference.id}"
    try:
        resolved = reference_path(project.name, str(project.folder_id), reference.device_class, str(reference.id))
        if resolved != expected or expected.resolve() != expected:
            raise _invalid()
    except (OSError, ValueError, RuntimeError):
        raise _invalid() from None
    return root, expected


def registered_path(spec):
    """Resolve only a registered role beneath the exact class and expected subdirectory."""
    root, folder = _folder(spec.reference)
    value = spec.relative
    if not isinstance(value, str) or not value or "\x00" in value:
        raise HistoryError("missing", "No file is registered for this evidence role.")
    normalized = value.replace("\\", "/")
    rel = Path(normalized)
    if rel.is_absolute() or PureWindowsPath(value).drive or ".." in rel.parts:
        raise _invalid()
    base = root if spec.kind == "reference" else folder
    candidate = base / rel
    try:
        expected_parent = folder / ("Images" if spec.role in IMAGE_ROLES else "Metadata" if spec.role == "metadata" else "Comparisons")
        if spec.kind == "comparison":
            expected_parent = expected_parent / str(spec.record.inspection_id)
        if candidate.parent != expected_parent or candidate.resolve() != candidate or expected_parent.resolve() != expected_parent:
            raise _invalid()
        suffix = candidate.suffix.lower()
        is_image = spec.role in IMAGE_ROLES or (spec.kind == "comparison" and spec.role == "annotation")
        if (is_image and (suffix not in IMAGE_EXTENSIONS or (suffix == ".bin" and spec.role != "source"))) or (
            not is_image and suffix != ".json"):
            raise _invalid()
    except (OSError, ValueError, RuntimeError):
        raise _invalid() from None
    return candidate


def file_spec(reference, record, kind, role, *, include_hash=True):
    if kind not in ("reference", "inspection", "comparison"):
        raise _invalid()
    if kind == "reference" and record.id != reference.id:
        raise _invalid()
    if kind == "inspection" and record.golden_reference_id != reference.id:
        raise _invalid()
    if kind == "comparison" and (record.golden_reference_id != reference.id or record.inspection.golden_reference_id != reference.id):
        raise _invalid()
    if kind == "comparison":
        if role == "annotation":
            return FileSpec(kind, record.id, role, record.annotation_path, record.annotation_sha256, record, reference)
        if role != "json":
            raise _invalid()
        return FileSpec(kind, record.id, role, record.result_path, record.result_sha256, record, reference)
    fields = {"source": "image_path" if kind == "reference" else "source_image_path",
              "canonical": "cropped_image_path" if kind == "reference" else "image_path",
              "annotated": "annotated_image_path", "metadata": "metadata_path"}
    if role not in fields:
        raise _invalid()
    metadata = record.metadata if include_hash else {}
    hashes = metadata.get("image_hashes", {}) if isinstance(metadata, dict) else {}
    if not isinstance(hashes, dict):
        hashes = {}
    key = {"source": "source_sha256", "canonical": "canonical_sha256", "annotated": "annotated_sha256"}.get(role)
    return FileSpec(kind, record.id, role, getattr(record, fields[role]), hashes.get(key) if key else "", record, reference)


def availability(spec):
    """A cheap existence check. Full integrity verification happens on access."""
    try:
        path = registered_path(spec)
        return "Present · unchecked" if path.is_file() else "Missing file"
    except HistoryError as exc:
        return "Missing file" if exc.state == "missing" else "Invalid location"
    except OSError:
        return "Unavailable"


def _strict_json(raw):
    def reject(_):
        raise ValueError("Non-finite value")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate key")
            result[key] = value
        return result
    try:
        result = json.loads(raw.decode("utf-8"), parse_constant=reject, object_pairs_hook=unique)
        if not isinstance(result, dict):
            raise ValueError("Object required")
        return result
    except (ValueError, UnicodeError, RecursionError):
        raise _failed() from None


def _metadata_identity(spec, data):
    record, ref = spec.record, spec.reference
    if not isinstance(data, dict) or data != record.metadata:
        raise _failed()
    try:
        valid = (data.get("project", {}).get("id") == str(ref.project_id) and
                 data.get("device_class", {}).get("name") == ref.device_class)
        if spec.kind == "reference":
            version = "panelsight.golden_reference.v2" if is_hierarchical(data.get("perception")) else "panelsight.golden_reference.v1"
            valid = valid and data.get("metadata_schema_version") == version and data.get("golden_reference_id") == str(ref.id) and data.get("version", 1) == ref.version and data.get("original_perception") == record.original_metadata
        else:
            version = "panelsight.inspection.v2" if is_hierarchical(data.get("perception")) else "panelsight.inspection.v1"
            valid = (valid and data.get("metadata_schema_version") == version and
                     data.get("inspection_id") == str(record.id) and data.get("panel_id") == record.panel_id and
                     data.get("attempt") == record.attempt_number and data.get("golden_reference", {}).get("id") == str(ref.id) and
                     data.get("golden_reference", {}).get("metadata_sha256") == record.reference_metadata_sha256 and
                     data.get("golden_reference", {}).get("image_sha256") == record.reference_image_sha256 and
                     data.get("original_perception") == record.original_perception and data.get("perception") == record.perception and
                     (data.get("corrections") or []) == record.corrections)
        if not valid:
            raise _failed()
    except (AttributeError, TypeError):
        raise _failed() from None


def _check_bindings(spec, digest):
    """Check immutable hashes recorded by linked submissions or comparisons when present."""
    if spec.kind == "reference" and spec.role in ("metadata", "canonical"):
        field = "reference_metadata_sha256" if spec.role == "metadata" else "reference_image_sha256"
        hashes = Inspection.objects.filter(golden_reference=spec.reference).exclude(**{field: ""}).values_list(field, flat=True).distinct()
    elif spec.kind == "inspection" and spec.role in ("metadata", "canonical"):
        from django.db.models import Q
        from hierarchical_comparison import SCHEMA_VERSION
        from hierarchical_comparison.schemas_v2 import SCHEMA_VERSION_V2
        field = "inspection_metadata_sha256" if spec.role == "metadata" else "inspection_image_sha256"
        # Error results can contain a canonicalized database hash rather than the
        # original file hash. Only verified evidence binds the stored bytes.
        hashes = ComparisonResult.objects.filter(inspection=spec.record, golden_reference=spec.reference).filter(
            Q(result__evidence__inspection_image_verified=True) |
            Q(schema_version__in=(SCHEMA_VERSION, SCHEMA_VERSION_V2), result__evidence__reference_metadata_digest_verified=True)).values_list(
            "result__evidence__" + field, flat=True).distinct()
    else:
        return
    if any(value and value != digest for value in hashes.iterator()):
        raise _failed()


@measured("evidence_read")
def open_verified(spec):
    """Return an open, verified file and MIME type. The caller owns the handle."""
    path = registered_path(spec)
    if spec.kind in ("reference", "inspection"):
        _metadata_identity(spec, spec.record.metadata)
    is_image = spec.role in IMAGE_ROLES or (spec.kind == "comparison" and spec.role == "annotation")
    limit = MAX_IMAGE_BYTES if is_image else MAX_METADATA_BYTES
    stream = None
    try:
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        stream = os.fdopen(os.open(path, flags), "rb")
        stat = os.fstat(stream.fileno())
        if path.resolve() != path or not os.path.samestat(stat, path.stat()) or stat.st_size > limit or not path.is_file():
            raise _failed()
        digest = hashlib.sha256()
        size = 0
        for chunk in iter(lambda: stream.read(128 * 1024), b""):
            size += len(chunk)
            if size > limit:
                raise _failed()
            digest.update(chunk)
        if is_image or spec.kind == "comparison":
            if not spec.expected_hash or digest.hexdigest() != spec.expected_hash:
                raise _failed()
        if spec.kind != "comparison":
            _check_bindings(spec, digest.hexdigest())
        stream.seek(0)
        if is_image:
            with Image.open(stream) as image:
                if image.format not in IMAGE_TYPES or image.width * image.height > MAX_IMAGE_PIXELS or image.width < 1 or image.height < 1:
                    raise _failed()
                if spec.role == "canonical":
                    info = (spec.record.metadata.get("perception") or {}).get("image") or {}
                    if (image.width, image.height) != (info.get("original_width"), info.get("original_height")):
                        raise _failed()
                content_type = IMAGE_TYPES[image.format]
                if image.format == "PNG":
                    image.verify()
                else:
                    image.load()
            # Pillow may close its input when leaving the context.
            if stream.closed:
                stream = path.open("rb")
                if not os.path.samestat(stat, os.fstat(stream.fileno())) or path.resolve() != path:
                    raise _failed()
        else:
            raw = stream.read(limit + 1)
            data = _strict_json(raw)
            if spec.kind == "comparison":
                if data != spec.record.result:
                    raise _failed()
            else:
                _metadata_identity(spec, data)
            content_type = "application/json"
        stream.seek(0)
        return stream, content_type
    except HistoryError:
        if stream:
            stream.close()
        raise
    except FileNotFoundError:
        if stream:
            stream.close()
        raise HistoryError("missing", "The registered file is missing.") from None
    except (OSError, ValueError, TypeError, AttributeError, RuntimeError, UnidentifiedImageError, Image.DecompressionBombError):
        if stream:
            stream.close()
        raise _failed() from None
