"""Evidence loading and integrity validation (no Django, no network).

Treats every metadata and image input as untrusted. Fatal integrity problems raise
EvidenceError with a stable processing error code; the engine turns them into ERROR results.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, UnidentifiedImageError
from pydantic import ValidationError

from inspection_engine.coordinates import AI_BOX_FORMAT, PIXEL_BOX_FORMAT
from inspection_engine.schemas import PerceptionResult, ProcessingStatus
from inspection_engine.v2_schemas import PerceptionV2
from inspection_engine.v2_review import validate_reviewed
from inspection_engine.v2_labels import label_assessment

from .exceptions import EvidenceError

REFERENCE_SCHEMA = "panelsight.golden_reference.v1"
INSPECTION_SCHEMA = "panelsight.inspection.v1"
PERCEPTION_SCHEMA = "panelsight.perception.v1"

MAX_METADATA_BYTES = 25 * 1024 * 1024
MAX_IMAGE_BYTES = 60 * 1024 * 1024
MAX_IMAGE_PIXELS = 80_000_000
MAX_OBSERVATIONS_PER_ROW = 128


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json_sha256(data: Any) -> str:
    return sha256_bytes(json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _reject_constant(value: str):
    raise ValueError(f"Non-finite JSON constant {value!r} is not allowed.")


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key.")
        result[key] = value
    return result


@dataclass
class MetadataInput:
    data: dict
    raw_sha256: str | None  # sha256 of the exact stored bytes when available


@dataclass
class ImageInput:
    rgb: np.ndarray
    sha256: str | None  # None for in-memory arrays (hash cannot be verified)
    width: int
    height: int


def load_metadata(value: Any, *, role: str, error_code: str) -> MetadataInput:
    """Accept a dict, raw JSON bytes, or a filesystem path (str/Path)."""
    if isinstance(value, dict):
        return MetadataInput(copy.deepcopy(value), None)
    if hasattr(value, "model_dump"):
        return MetadataInput(value.model_dump(mode="json"), None)
    if isinstance(value, (str, Path)):
        path = Path(value)
        try:
            if path.stat().st_size > MAX_METADATA_BYTES:
                raise EvidenceError(error_code, f"{role} metadata file is too large.")
            raw = path.read_bytes()
        except OSError as exc:
            raise EvidenceError("MISSING_EVIDENCE", f"{role} metadata file is missing or unreadable.") from exc
    elif isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
    elif value is None:
        raise EvidenceError("MISSING_EVIDENCE", f"{role} metadata was not provided.")
    else:
        raise EvidenceError(error_code, f"Unsupported {role} metadata input type.")
    if len(raw) > MAX_METADATA_BYTES:
        raise EvidenceError(error_code, f"{role} metadata is too large.")
    try:
        data = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant, object_pairs_hook=_unique_keys)
    except (UnicodeDecodeError, ValueError) as exc:
        raise EvidenceError(error_code, f"{role} metadata is not valid UTF-8 JSON.") from exc
    if not isinstance(data, dict):
        raise EvidenceError(error_code, f"{role} metadata must be a JSON object.")
    return MetadataInput(data, sha256_bytes(raw))


def load_image(value: Any, *, role: str, array_color_space: str = "RGB") -> ImageInput:
    """Accept PNG/JPEG bytes, a path, or an explicit uint8 NumPy array (RGB/BGR/GRAY)."""
    if value is None:
        raise EvidenceError("MISSING_EVIDENCE", f"{role} canonical image was not provided.")
    if isinstance(value, np.ndarray):
        array = value
        if array.dtype != np.uint8 or array.ndim not in (2, 3) or (array.ndim == 3 and array.shape[2] not in (3, 4)):
            raise EvidenceError("MISSING_EVIDENCE", f"{role} image array must be uint8 HxW, HxWx3 or HxWx4.")
        if array.size == 0 or array.shape[0] * array.shape[1] > MAX_IMAGE_PIXELS:
            raise EvidenceError("MISSING_EVIDENCE", f"{role} image array has invalid dimensions.")
        if array.ndim == 2:
            rgb = np.repeat(array[:, :, None], 3, axis=2)
        else:
            rgb = array[:, :, :3]
            if array_color_space.upper().startswith("BGR"):
                rgb = rgb[:, :, ::-1]
            elif not array_color_space.upper().startswith("RGB"):
                raise EvidenceError("MISSING_EVIDENCE", "array_color_space must be RGB, RGBA, BGR, BGRA or GRAY.")
        rgb = np.ascontiguousarray(rgb).copy()
        return ImageInput(rgb, None, int(rgb.shape[1]), int(rgb.shape[0]))
    if isinstance(value, (str, Path)):
        path = Path(value)
        try:
            if path.stat().st_size > MAX_IMAGE_BYTES:
                raise EvidenceError("MISSING_EVIDENCE", f"{role} image file is too large.")
            raw = path.read_bytes()
        except OSError as exc:
            raise EvidenceError("MISSING_EVIDENCE", f"{role} canonical image file is missing or unreadable.") from exc
    elif isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
    else:
        raise EvidenceError("MISSING_EVIDENCE", f"Unsupported {role} image input type.")
    if len(raw) > MAX_IMAGE_BYTES:
        raise EvidenceError("MISSING_EVIDENCE", f"{role} image is too large.")
    try:
        with Image.open(io.BytesIO(raw)) as im:
            width, height = im.size
            if width * height > MAX_IMAGE_PIXELS or width < 1 or height < 1:
                raise EvidenceError("MISSING_EVIDENCE", f"{role} image dimensions exceed safety limits.")
            if im.format not in {"PNG", "JPEG", "WEBP", "BMP", "TIFF"}:
                raise EvidenceError("MISSING_EVIDENCE", f"{role} image format is not supported.")
            # Canonical crops are already orientation corrected; EXIF is intentionally ignored so
            # box_px keeps referring to the stored pixel grid.
            rgb = np.asarray(im.convert("RGB"), dtype=np.uint8).copy()
    except EvidenceError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise EvidenceError("MISSING_EVIDENCE", f"{role} image is corrupt or unreadable.") from exc
    return ImageInput(rgb, sha256_bytes(raw), int(rgb.shape[1]), int(rgb.shape[0]))


def parse_perception(data: Any, *, role: str, error_code: str) -> PerceptionResult:
    if not isinstance(data, dict):
        raise EvidenceError("MISSING_EVIDENCE", f"{role} perception is missing.")
    if data.get("schema_version") != PERCEPTION_SCHEMA:
        raise EvidenceError("UNSUPPORTED_SCHEMA", f"{role} perception schema version is unsupported.")
    try:
        return PerceptionResult.model_validate(data)
    except ValidationError as exc:
        raise EvidenceError(error_code, f"{role} perception does not match panelsight.perception.v1.",
                            errors=len(exc.errors())) from exc


@dataclass
class Evidence:
    reference: dict
    inspection: dict
    reference_digest: str | None
    reference_digest_verified: bool
    inspection_digest: str
    ref_perception: PerceptionResult
    ref_original: PerceptionResult
    insp_perception: PerceptionResult
    insp_original: PerceptionResult
    ref_image: ImageInput
    insp_image: ImageInput
    ref_image_sha: str
    insp_image_sha: str
    ref_image_verified: bool
    insp_image_verified: bool
    review_notes: list[tuple[str, str]] = field(default_factory=list)  # (code, message)


def use_registered_device_name(evidence: Evidence, name: str) -> None:
    """Project the operator's name onto verified evidence for comparison."""
    if (not name or _get(evidence.reference, "device_class", "name") != name or
            _get(evidence.inspection, "device_class", "name") != name):
        raise EvidenceError("REFERENCE_IDENTITY_MISMATCH", "The registered device name is inconsistent.")
    for perception in (evidence.insp_original, evidence.insp_perception):
        if perception.device is None or perception.device.name != name:
            raise EvidenceError("INVALID_INSPECTION_METADATA", "The inspection device name is inconsistent.")
    # Legacy references may contain an extracted name. Keep the verified stored
    # evidence and digest intact while projecting the registered name for comparison.
    for perception in (evidence.ref_original, evidence.ref_perception):
        if perception.device is not None:
            perception.device = perception.device.model_copy(update={"name": name})
    evidence.reference = {
        **evidence.reference,
        "corrections": [entry for entry in evidence.reference.get("corrections", [])
                        if not (isinstance(entry, dict) and entry.get("obs_id") == "DEVICE"
                                and entry.get("field") == "name")],
    }


def _get(d: dict, *keys, default=None):
    cur: Any = d
    for key in keys:
        if not isinstance(cur, dict) or key not in cur:
            return default
        cur = cur[key]
    return cur


def _check_boxes(p: PerceptionResult, role: str, code: str) -> None:
    if any(len(getattr(p, row)) > MAX_OBSERVATIONS_PER_ROW for row in ("upper", "lower", "unassigned")):
        raise EvidenceError(code, f"{role} exceeds the supported observation limit.")
    if (p.device is not None and p.device.obs_id != "DEVICE") or (
            p.device_id is not None and p.device_id.obs_id != "DEVICE_ID"):
        raise EvidenceError(code, f"{role} device observation identity is invalid.")
    ids: list[str] = []
    entries = ([p.device] if p.device else []) + p.observations()
    for obs in entries:
        ids.append(obs.obs_id)
        box = obs.box_px
        if box is None:
            if obs.box_valid:
                raise EvidenceError(code, f"{role} {obs.obs_id} is marked box_valid without coordinates.")
            continue
        if len(box) != 4 or any(isinstance(v, bool) or not isinstance(v, int) for v in box):
            raise EvidenceError(code, f"{role} {obs.obs_id} box_px is not four integers.")
    if len(ids) != len(set(ids)):
        raise EvidenceError(code, f"{role} observation identifiers are not unique.")
    for row_name, items in (("upper", p.upper), ("lower", p.lower), ("unassigned", p.unassigned)):
        for obs in items:
            if obs.row not in (row_name, None) or obs.kind != "ferrule":
                raise EvidenceError(code, f"{role} {obs.obs_id} is stored in {row_name} with inconsistent row/kind.")
    if p.device_id is not None and p.device_id.kind != "device_id":
        raise EvidenceError(code, f"{role} device ID observation has an inconsistent kind.")


def _check_image_binding(p: PerceptionResult, image: ImageInput, image_sha: str, role: str, code: str) -> None:
    if p.image is None:
        raise EvidenceError(code, f"{role} perception has no canonical image record.")
    if p.image.sha256 != image_sha:
        raise EvidenceError("IMAGE_HASH_MISMATCH", f"{role} perception refers to a different canonical image.")
    if (p.image.original_width, p.image.original_height) != (image.width, image.height):
        raise EvidenceError(code, f"{role} image dimensions do not match the perception metadata.",
                            perception=[p.image.original_width, p.image.original_height],
                            image=[image.width, image.height])
    if p.coordinates.box_px != PIXEL_BOX_FORMAT or p.coordinates.ai_box != AI_BOX_FORMAT:
        raise EvidenceError(code, f"{role} coordinate conventions are not supported.")


def _same_image(a: PerceptionResult, b: PerceptionResult, role: str, code: str) -> None:
    if (a.inspection_id != b.inspection_id or a.image is None or b.image is None or a.image.sha256 != b.image.sha256
            or a.image.original_width != b.image.original_width or a.image.original_height != b.image.original_height):
        raise EvidenceError(code, f"{role} original and reviewed perception do not describe the same image.")


def load_evidence(golden_reference: Any, inspection: Any, reference_image: Any, inspection_image: Any, *,
                  reference_metadata_sha256: str | None = None, verify_reference_digest: bool = True,
                  array_color_space: str = "RGB") -> Evidence:
    ref_in = load_metadata(golden_reference, role="Golden Reference", error_code="INVALID_REFERENCE_METADATA")
    insp_in = load_metadata(inspection, role="Inspection", error_code="INVALID_INSPECTION_METADATA")
    ref, insp = ref_in.data, insp_in.data
    notes: list[tuple[str, str]] = []

    if ref.get("metadata_schema_version") not in (REFERENCE_SCHEMA, "panelsight.golden_reference.v2"):
        raise EvidenceError("UNSUPPORTED_SCHEMA", "Golden Reference metadata schema is unsupported.",
                            found=str(ref.get("metadata_schema_version"))[:64])
    if insp.get("metadata_schema_version") not in (INSPECTION_SCHEMA, "panelsight.inspection.v2"):
        raise EvidenceError("UNSUPPORTED_SCHEMA", "Inspection metadata schema is unsupported.",
                            found=str(insp.get("metadata_schema_version"))[:64])

    ref_id = ref.get("golden_reference_id")
    insp_id = insp.get("inspection_id")
    if not isinstance(ref_id, str) or not ref_id:
        raise EvidenceError("INVALID_REFERENCE_METADATA", "Golden Reference identity is missing.")
    if not isinstance(insp_id, str) or not insp_id:
        raise EvidenceError("INVALID_INSPECTION_METADATA", "Inspection identity is missing.")
    if _get(insp, "golden_reference", "id") != ref_id:
        raise EvidenceError("REFERENCE_IDENTITY_MISMATCH", "Inspection is bound to a different Golden Reference.")
    if _get(insp, "project", "id") != _get(ref, "project", "id") or not _get(ref, "project", "id"):
        raise EvidenceError("REFERENCE_IDENTITY_MISMATCH", "Inspection and Golden Reference belong to different projects.")
    if _get(insp, "device_class", "name") != _get(ref, "device_class", "name") or not _get(ref, "device_class", "name"):
        raise EvidenceError("REFERENCE_IDENTITY_MISMATCH", "Inspection and Golden Reference Device Classes differ.")
    ref_version = ref.get("version")
    if isinstance(ref_version, bool) or not isinstance(ref_version, int) or ref_version < 1:
        raise EvidenceError("INVALID_REFERENCE_METADATA", "Golden Reference version is invalid.")
    bound_version = _get(insp, "golden_reference", "version")
    if isinstance(bound_version, bool) or bound_version != ref_version:
        raise EvidenceError("REFERENCE_VERSION_MISMATCH", "Inspection was created against a different reference version.")

    # Reference metadata digest = sha256 of the stored metadata file bytes (Phase 3 binding).
    digest = ref_in.raw_sha256 or reference_metadata_sha256
    if ref_in.raw_sha256 and reference_metadata_sha256 and ref_in.raw_sha256 != reference_metadata_sha256:
        raise EvidenceError("REFERENCE_HASH_MISMATCH", "Supplied reference digest does not match the metadata bytes.")
    digest_verified = ref_in.raw_sha256 is not None
    if digest is None:
        if verify_reference_digest:
            raise EvidenceError("MISSING_EVIDENCE", "Golden Reference metadata bytes or digest are required for binding verification.")
        notes.append(("EVIDENCE_NOT_VERIFIED", "Golden Reference metadata digest was not verified (dictionary input)."))
    elif _get(insp, "golden_reference", "metadata_sha256") != digest:
        raise EvidenceError("REFERENCE_HASH_MISMATCH", "Golden Reference metadata digest does not match the inspection binding.")
    if not ref_in.raw_sha256 and reference_metadata_sha256:
        notes.append(("EVIDENCE_NOT_VERIFIED", "Golden Reference digest was supplied by the caller, not recomputed from bytes."))
        digest_verified = False

    ref_canonical = _get(ref, "image_hashes", "canonical_sha256")
    insp_canonical = _get(insp, "image_hashes", "canonical_sha256")
    if not isinstance(ref_canonical, str) or not ref_canonical:
        raise EvidenceError("INVALID_REFERENCE_METADATA", "Golden Reference canonical image hash is missing.")
    if not isinstance(insp_canonical, str) or not insp_canonical:
        raise EvidenceError("INVALID_INSPECTION_METADATA", "Inspection canonical image hash is missing.")
    if _get(insp, "golden_reference", "image_sha256") != ref_canonical:
        raise EvidenceError("REFERENCE_HASH_MISMATCH", "Reference image digest does not match the inspection binding.")

    ref_image = load_image(reference_image, role="Golden Reference", array_color_space=array_color_space)
    insp_image = load_image(inspection_image, role="Inspection", array_color_space=array_color_space)
    for role, image, expected in (("Golden Reference", ref_image, ref_canonical), ("Inspection", insp_image, insp_canonical)):
        if image.sha256 is None:
            notes.append(("EVIDENCE_NOT_VERIFIED", f"{role} image was supplied as an array; its hash was not verified."))
        elif image.sha256 != expected:
            raise EvidenceError("IMAGE_HASH_MISMATCH", f"{role} canonical image does not match its metadata hash.")

    if (ref.get("metadata_schema_version") == "panelsight.golden_reference.v2" or
            insp.get("metadata_schema_version") == "panelsight.inspection.v2" or
            any(isinstance(x.get("perception"), dict) and x["perception"].get("schema_version") == "panelsight.perception.v2"
                for x in (ref, insp))):
        findings = []
        for data, image, image_sha, role, code, version in (
            (ref, ref_image, ref_canonical, "Golden Reference", "INVALID_REFERENCE_METADATA", "panelsight.golden_reference.v2"),
            (insp, insp_image, insp_canonical, "Inspection", "INVALID_INSPECTION_METADATA", "panelsight.inspection.v2"),
        ):
            if data.get("metadata_schema_version") != version:
                legacy = parse_perception(data.get("perception"), role=role, error_code=code)
                legacy_original = parse_perception(data.get("original_perception"), role=role, error_code=code)
                _same_image(legacy, legacy_original, role, code)
                _check_image_binding(legacy, image, image_sha, role, code)
                if legacy.status == ProcessingStatus.ERROR:
                    raise EvidenceError(code, f"{role} perception has processing status ERROR.")
                continue
            try:
                reviewed = PerceptionV2.model_validate(data.get("perception"))
                original = PerceptionV2.model_validate(data.get("original_perception"))
                validate_reviewed(data["original_perception"], data["perception"], data.get("corrections", []))
            except (ValueError, TypeError, KeyError) as exc:
                raise EvidenceError(code, f"{role} hierarchical evidence or correction audit is invalid.") from exc
            if reviewed.status == ProcessingStatus.ERROR:
                raise EvidenceError(code, f"{role} perception has processing status ERROR.")
            _same_image(reviewed, original, role, code)
            _check_image_binding(reviewed, image, image_sha, role, code)
            if role == "Inspection":
                if data.get("processing_status") not in (None, reviewed.status.value):
                    raise EvidenceError(code, "Inspection processing status disagrees with its perception.")
                blocking = {"INVALID_BOX", "MISSING_BOX", "MALFORMED_OBSERVATION", "MISSING_FIELD",
                            "INVALID_FIELD", "RESPONSE_TRUNCATED", "LIMIT_EXCEEDED"}
                safe = (image.sha256 is not None and ref_image.sha256 is not None and digest_verified and
                        not any(i.code.value in blocking for i in reviewed.issues))
                for device in [*reviewed.devices, *reviewed.partial_devices]:
                    assessment = label_assessment(device, partial=device in reviewed.partial_devices)
                    if assessment == "missing" and safe:
                        findings.append({"code": "MISSING_DEVICE_LABEL", "category": "defect", "evidence": "confirmed",
                                         "message": f"Missing device label on {device.obs_id}.",
                                         "observed_obs_id": device.obs_id, "observed_box_px": device.device.box_px})
                    elif assessment:
                        label = device.device_id
                        code = ("UNREADABLE_DEVICE_ID" if label.status in ("unreadable", "unavailable") and
                                label.label_visibility == "present" else "AMBIGUOUS_DEVICE_ID")
                        findings.append({"code": code, "category": "review", "evidence": "uncertain",
                                         "message": f"Review device label on {device.obs_id}.",
                                         "observed_obs_id": device.obs_id, "observed_box_px": device.device.box_px})
        raise EvidenceError("UNSUPPORTED_SCHEMA",
                            "Hierarchical comparison is unsupported. Review the complete device groups manually.",
                            label_findings=findings)

    ref_p = parse_perception(ref.get("perception"), role="Golden Reference", error_code="INVALID_REFERENCE_METADATA")
    ref_o = parse_perception(ref.get("original_perception"), role="Golden Reference original",
                             error_code="INVALID_REFERENCE_METADATA")
    insp_p = parse_perception(insp.get("perception"), role="Inspection", error_code="INVALID_INSPECTION_METADATA")
    insp_o = parse_perception(insp.get("original_perception"), role="Inspection original",
                              error_code="INVALID_INSPECTION_METADATA")
    for p, role, code in ((ref_p, "Golden Reference", "INVALID_REFERENCE_METADATA"),
                          (insp_p, "Inspection", "INVALID_INSPECTION_METADATA")):
        if p.status == ProcessingStatus.ERROR:
            raise EvidenceError(code, f"{role} perception has processing status ERROR.")
    _same_image(ref_p, ref_o, "Golden Reference", "INVALID_REFERENCE_METADATA")
    _same_image(insp_p, insp_o, "Inspection", "INVALID_INSPECTION_METADATA")
    _check_image_binding(ref_p, ref_image, ref_canonical, "Golden Reference", "INVALID_REFERENCE_METADATA")
    _check_image_binding(insp_p, insp_image, insp_canonical, "Inspection", "INVALID_INSPECTION_METADATA")
    for p, role, code in ((ref_p, "Golden Reference", "INVALID_REFERENCE_METADATA"),
                          (ref_o, "Golden Reference original", "INVALID_REFERENCE_METADATA"),
                          (insp_p, "Inspection", "INVALID_INSPECTION_METADATA"),
                          (insp_o, "Inspection original", "INVALID_INSPECTION_METADATA")):
        _check_boxes(p, role, code)
    if insp.get("processing_status") not in (None, insp_p.status.value):
        raise EvidenceError("INVALID_INSPECTION_METADATA", "Inspection processing status disagrees with its perception.")

    return Evidence(
        reference=ref, inspection=insp, reference_digest=digest, reference_digest_verified=digest_verified,
        inspection_digest=insp_in.raw_sha256 or canonical_json_sha256(insp),
        ref_perception=ref_p, ref_original=ref_o, insp_perception=insp_p, insp_original=insp_o,
        ref_image=ref_image, insp_image=insp_image, ref_image_sha=ref_canonical, insp_image_sha=insp_canonical,
        ref_image_verified=ref_image.sha256 is not None, insp_image_verified=insp_image.sha256 is not None,
        review_notes=notes,
    )


def finite_box(box: Any) -> bool:
    return (isinstance(box, (list, tuple)) and len(box) == 4 and
            all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in box))
