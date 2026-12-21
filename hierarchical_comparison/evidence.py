"""Module A - evidence loading and integrity validation (offline, no Django, no network).

Every input is untrusted. Fatal problems raise EvidenceError with a stable error code;
the engine converts them into an ERROR result. Inputs are deep-copied or re-validated
from dumps and are never modified.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

import numpy as np
from PIL import Image, UnidentifiedImageError
from pydantic import ValidationError

from inspection_engine.coordinates import AI_BOX_FORMAT, PIXEL_BOX_FORMAT
from inspection_engine.v2_review import validate_reviewed
from inspection_engine.v2_schemas import PerceptionV2
from spatial_engine.config import SpatialConfig, load_spatial_config
from spatial_engine.engine import coerce_perception, require_spatial_integrity, source_ref
from spatial_engine.exceptions import IntegrityError, ReferenceMismatchError, SpatialError
from spatial_engine.schemas import SpatialEvidence
from spatial_engine.slot_localization import check_reference
from spatial_engine.slot_schemas import TerminalSlotModel

from .attestations import AbsenceAttestation
from .exceptions import EvidenceError

REFERENCE_SCHEMA_V2 = "panelsight.golden_reference.v2"
INSPECTION_SCHEMA_V2 = "panelsight.inspection.v2"
MAX_METADATA_BYTES = 25 * 1024 * 1024
MAX_EVIDENCE_BYTES = 64 * 1024 * 1024
MAX_IMAGE_BYTES = 60 * 1024 * 1024
MAX_IMAGE_PIXELS = 80_000_000


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _reject_constant(value):
    raise ValueError(f"Non-finite JSON constant {value!r}")


def _unique_keys(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("Duplicate JSON key")
        out[key] = value
    return out


def _parse(raw: bytes, code: str, role: str):
    try:
        return json.loads(raw.decode("utf-8"), parse_constant=_reject_constant, object_pairs_hook=_unique_keys)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise EvidenceError(code, f"{role} is not valid UTF-8 JSON.") from exc


def _read(value: Any, code: str, role: str, limit: int) -> tuple[Any, bytes | None]:
    """Return (data, exact_bytes_or_None)."""
    if value is None:
        raise EvidenceError("MISSING_EVIDENCE", f"{role} was not provided.")
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json"), None
    if isinstance(value, Mapping):
        try:
            return copy.deepcopy(dict(value)), None
        except Exception as exc:  # pragma: no cover - defensive
            raise EvidenceError(code, f"{role} cannot be copied.") from exc
    if isinstance(value, (str, Path)):
        try:
            path = Path(value)
            if path.stat().st_size > limit:
                raise EvidenceError(code, f"{role} file is too large.")
            raw = path.read_bytes()
        except OSError as exc:
            raise EvidenceError("MISSING_EVIDENCE", f"{role} file is missing or unreadable.") from exc
    elif isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
    else:
        raise EvidenceError(code, f"Unsupported {role} input type.")
    if len(raw) > limit:
        raise EvidenceError(code, f"{role} is too large.")
    return _parse(raw, code, role), raw


@dataclass
class LoadedImage:
    width: int
    height: int
    sha256: str | None
    rgb: np.ndarray


def load_image(value: Any, role: str) -> LoadedImage:
    if value is None:
        raise EvidenceError("MISSING_EVIDENCE", f"{role} canonical image was not provided.")
    if isinstance(value, np.ndarray):
        if value.dtype != np.uint8 or value.ndim != 3 or value.shape[2] != 3 or not value.size or \
                value.shape[0] * value.shape[1] > MAX_IMAGE_PIXELS:
            raise EvidenceError("MISSING_EVIDENCE", f"{role} image array must be bounded uint8 HxWx3 RGB.")
        rgb = np.ascontiguousarray(value).copy()
        return LoadedImage(int(rgb.shape[1]), int(rgb.shape[0]), None, rgb)
    if isinstance(value, (str, Path)):
        try:
            path = Path(value)
            if path.stat().st_size > MAX_IMAGE_BYTES:
                raise EvidenceError("MISSING_EVIDENCE", f"{role} image file is too large.")
            raw = path.read_bytes()
        except OSError as exc:
            raise EvidenceError("MISSING_EVIDENCE", f"{role} image file is missing or unreadable.") from exc
    elif isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
    else:
        raise EvidenceError("MISSING_EVIDENCE", f"Unsupported {role} image input type.")
    if len(raw) > MAX_IMAGE_BYTES:
        raise EvidenceError("MISSING_EVIDENCE", f"{role} image is too large.")
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if im.size[0] * im.size[1] > MAX_IMAGE_PIXELS:
                raise EvidenceError("MISSING_EVIDENCE", f"{role} image exceeds safety limits.")
            if im.format not in {"PNG", "JPEG", "WEBP", "BMP", "TIFF"}:
                raise EvidenceError("MISSING_EVIDENCE", f"{role} image format is not supported.")
            rgb = np.asarray(im.convert("RGB"), dtype=np.uint8).copy()
    except EvidenceError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise EvidenceError("MISSING_EVIDENCE", f"{role} image is corrupt or unreadable.") from exc
    return LoadedImage(int(rgb.shape[1]), int(rgb.shape[0]), sha256_bytes(raw), rgb)


@dataclass
class ComparisonInputs:
    """Everything Phase 4 consumes. Paths, bytes, mappings or validated models are accepted."""
    golden_reference: Any
    inspection: Any
    reference_image: Any
    inspection_image: Any
    reference_spatial: Any
    inspection_spatial: Any
    slot_model: Any
    reference_verification: Any = None
    inspection_verification: Any = None
    absence_attestations: Iterable[Any] = ()
    reference_metadata_sha256: str | None = None
    spatial_config: Any = None
    wiring_signature: Any = None          # Phase 5: approved panelsight.wiring_signature.v1
    absence_verification: Any = None      # Phase 5: sealed panelsight.absence_verification.v1


@dataclass
class SideEvidence:
    role: str
    metadata: dict
    perception: PerceptionV2          # reviewed perception (corrections applied, audited)
    original: PerceptionV2            # original primary perception
    corrected_obs_ids: set[str]
    spatial: SpatialEvidence
    spatial_bound_to: str
    verification: Any | None
    image: LoadedImage
    canonical_sha256: str


@dataclass
class ValidatedEvidence:
    reference: SideEvidence
    inspection: SideEvidence
    slot_model: TerminalSlotModel
    spatial_config: SpatialConfig
    reference_digest: str | None
    reference_digest_verified: bool
    inspection_digest: str
    attestations: dict[tuple[str, str], AbsenceAttestation]
    notes: list[tuple[str, str]] = field(default_factory=list)

    @property
    def identity(self) -> dict:
        ref = self.reference.metadata
        return {"golden_reference_id": ref.get("golden_reference_id"), "golden_reference_version": ref.get("version"),
                "project_id": _get(ref, "project", "id"), "device_class": _get(ref, "device_class", "name"),
                "inspection_id": self.inspection.metadata.get("inspection_id")}


def _get(d, *keys):
    cur = d
    for key in keys:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def _perception(data: Any, role: str, code: str) -> PerceptionV2:
    if not isinstance(data, dict):
        raise EvidenceError("MISSING_EVIDENCE", f"{role} perception is missing.")
    if data.get("schema_version") != "panelsight.perception.v2":
        raise EvidenceError("UNSUPPORTED_SCHEMA", f"{role} perception is not panelsight.perception.v2.")
    try:
        return coerce_perception(data)
    except SpatialError as exc:
        raise EvidenceError(code, f"{role} perception violates the panelsight.perception.v2 contract.") from exc


def _side(meta: dict, role: str, code: str, image: LoadedImage, canonical: str, spatial_value: Any,
          verification_value: Any, notes: list) -> SideEvidence:
    reviewed = _perception(meta.get("perception"), role, code)
    original = _perception(meta.get("original_perception"), role + " original", code)
    corrections = meta.get("corrections", [])
    try:
        validate_reviewed(meta["original_perception"], meta["perception"], corrections)
    except (ValueError, TypeError, KeyError) as exc:
        raise EvidenceError("CORRECTION_AUDIT_INVALID", f"{role} reviewed OCR does not replay from its correction audit.") from exc
    corrected = {e["obs_id"] for e in corrections}
    for p in (reviewed, original):
        if p.status.value == "ERROR":
            raise EvidenceError("PERCEPTION_ERROR", f"{role} perception has processing status ERROR.")
        if p.image is None:
            raise EvidenceError(code, f"{role} perception has no image record.")
        if p.image.sha256 != canonical:
            raise EvidenceError("IMAGE_HASH_MISMATCH", f"{role} perception refers to a different canonical image.")
        if (p.image.original_width, p.image.original_height) != (image.width, image.height):
            raise EvidenceError(code, f"{role} image dimensions do not match the perception.")
        if p.coordinates.box_px != PIXEL_BOX_FORMAT or p.coordinates.ai_box != AI_BOX_FORMAT:
            raise EvidenceError(code, f"{role} coordinate conventions are not supported.")
    if reviewed.inspection_id != original.inspection_id or reviewed.timestamp != original.timestamp:
        raise EvidenceError(code, f"{role} original and reviewed perception describe different runs.")
    # Spatial evidence (Phase 2): integrity and exact source binding.
    try:
        data, _ = _read(spatial_value, code, f"{role} spatial evidence", MAX_EVIDENCE_BYTES)
        if data.get("schema_version") != "panelsight.spatial.v1":
            raise EvidenceError("UNSUPPORTED_SCHEMA", f"{role} spatial evidence schema is unsupported.")
        spatial = require_spatial_integrity(SpatialEvidence.model_validate(data))
    except EvidenceError:
        raise
    except IntegrityError as exc:
        raise EvidenceError("INTEGRITY_FAILURE", f"{role} spatial evidence digest does not match its content.") from exc
    except (ValidationError, SpatialError, ValueError, TypeError) as exc:
        raise EvidenceError("INTEGRITY_FAILURE", f"{role} spatial evidence is invalid.") from exc
    if spatial.source == source_ref(original):
        bound = "original"
    elif spatial.source == source_ref(reviewed):
        bound = "reviewed"
    else:
        raise EvidenceError("EVIDENCE_BINDING_MISMATCH", f"{role} spatial evidence was produced from other perception evidence.")
    devices = {d.obs_id for d in [*reviewed.devices, *reviewed.partial_devices]}
    ferrules = {o.obs_id for o in reviewed.observations() if o.kind == "ferrule"}
    if {f.device_obs_id for f in spatial.frames} != devices or {a.obs_id for a in spatial.associations} != ferrules:
        raise EvidenceError("EVIDENCE_BINDING_MISMATCH", f"{role} spatial observation identities disagree with the perception.")
    verification = None
    if verification_value is not None:
        try:
            from adaptive_verification.schemas import VerificationEvidence
            vdata, _ = _read(verification_value, code, f"{role} verification evidence", MAX_EVIDENCE_BYTES)
            verification = VerificationEvidence.model_validate(vdata)
            verification.require_integrity()
        except EvidenceError:
            raise
        except (ValidationError, ValueError, TypeError) as exc:
            raise EvidenceError("INTEGRITY_FAILURE", f"{role} verification evidence is invalid or modified.") from exc
        if verification.source != spatial.source or verification.spatial_sha256 != spatial.spatial_sha256:
            raise EvidenceError("EVIDENCE_BINDING_MISMATCH", f"{role} verification evidence is bound to other evidence.")
        known = devices | {o.obs_id for o in reviewed.observations()}
        if any(d.obs_id not in known for d in verification.decisions):
            raise EvidenceError("EVIDENCE_BINDING_MISMATCH", f"{role} verification references unknown observations.")
    return SideEvidence(role, meta, reviewed, original, corrected, spatial, bound, verification, image, canonical)


def validate_evidence(inputs: ComparisonInputs, *, evidence_config=None,
                      extra_attestation_targets: frozenset[str] = frozenset()) -> ValidatedEvidence:
    notes: list[tuple[str, str]] = []
    ref, ref_raw = _read(inputs.golden_reference, "INVALID_REFERENCE_METADATA", "Golden Reference metadata", MAX_METADATA_BYTES)
    insp, insp_raw = _read(inputs.inspection, "INVALID_INSPECTION_METADATA", "Inspection metadata", MAX_METADATA_BYTES)
    if not isinstance(ref, dict) or not isinstance(insp, dict):
        raise EvidenceError("INVALID_REFERENCE_METADATA", "Metadata must be JSON objects.")
    if ref.get("metadata_schema_version") != REFERENCE_SCHEMA_V2:
        raise EvidenceError("UNSUPPORTED_SCHEMA", "Hierarchical comparison requires panelsight.golden_reference.v2 metadata.")
    if insp.get("metadata_schema_version") != INSPECTION_SCHEMA_V2:
        raise EvidenceError("UNSUPPORTED_SCHEMA", "Hierarchical comparison requires panelsight.inspection.v2 metadata.")
    ref_id, insp_id = ref.get("golden_reference_id"), insp.get("inspection_id")
    if not isinstance(ref_id, str) or not ref_id:
        raise EvidenceError("INVALID_REFERENCE_METADATA", "Golden Reference identity is missing.")
    if not isinstance(insp_id, str) or not insp_id:
        raise EvidenceError("INVALID_INSPECTION_METADATA", "Inspection identity is missing.")
    if _get(insp, "golden_reference", "id") != ref_id:
        raise EvidenceError("REFERENCE_IDENTITY_MISMATCH", "Inspection is bound to a different Golden Reference.")
    if not _get(ref, "project", "id") or _get(insp, "project", "id") != _get(ref, "project", "id"):
        raise EvidenceError("REFERENCE_IDENTITY_MISMATCH", "Inspection and Golden Reference belong to different projects.")
    if not _get(ref, "device_class", "name") or _get(insp, "device_class", "name") != _get(ref, "device_class", "name"):
        raise EvidenceError("REFERENCE_IDENTITY_MISMATCH", "Inspection and Golden Reference Device Classes differ.")
    version = ref.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise EvidenceError("INVALID_REFERENCE_METADATA", "Golden Reference version is invalid.")
    bound_version = _get(insp, "golden_reference", "version")
    if isinstance(bound_version, bool) or bound_version != version:
        raise EvidenceError("REFERENCE_VERSION_MISMATCH", "Inspection was created against a different reference version.")
    digest = sha256_bytes(ref_raw) if ref_raw is not None else inputs.reference_metadata_sha256
    if ref_raw is not None and inputs.reference_metadata_sha256 and digest != inputs.reference_metadata_sha256:
        raise EvidenceError("REFERENCE_HASH_MISMATCH", "Supplied reference digest does not match the metadata bytes.")
    if digest is None:
        raise EvidenceError("MISSING_EVIDENCE", "Golden Reference metadata bytes or digest are required for binding verification.")
    if _get(insp, "golden_reference", "metadata_sha256") != digest:
        raise EvidenceError("REFERENCE_HASH_MISMATCH", "Golden Reference metadata digest does not match the inspection binding.")
    digest_verified = ref_raw is not None
    if not digest_verified:
        notes.append(("EVIDENCE_NOT_VERIFIED", "Golden Reference digest was supplied by the caller, not recomputed from bytes."))
    ref_canonical, insp_canonical = _get(ref, "image_hashes", "canonical_sha256"), _get(insp, "image_hashes", "canonical_sha256")
    if not isinstance(ref_canonical, str) or not ref_canonical:
        raise EvidenceError("INVALID_REFERENCE_METADATA", "Golden Reference canonical image hash is missing.")
    if not isinstance(insp_canonical, str) or not insp_canonical:
        raise EvidenceError("INVALID_INSPECTION_METADATA", "Inspection canonical image hash is missing.")
    if _get(insp, "golden_reference", "image_sha256") != ref_canonical:
        raise EvidenceError("REFERENCE_HASH_MISMATCH", "Reference image digest does not match the inspection binding.")
    ref_img, insp_img = load_image(inputs.reference_image, "Golden Reference"), load_image(inputs.inspection_image, "Inspection")
    for role, img, expected in (("Golden Reference", ref_img, ref_canonical), ("Inspection", insp_img, insp_canonical)):
        if img.sha256 is None:
            notes.append(("EVIDENCE_NOT_VERIFIED", f"{role} image was supplied as an array; its hash was not verified."))
        elif img.sha256 != expected:
            raise EvidenceError("IMAGE_HASH_MISMATCH", f"{role} canonical image does not match its metadata hash.")
    reference = _side(ref, "Golden Reference", "INVALID_REFERENCE_METADATA", ref_img, ref_canonical,
                      inputs.reference_spatial, inputs.reference_verification, notes)
    inspection = _side(insp, "Inspection", "INVALID_INSPECTION_METADATA", insp_img, insp_canonical,
                       inputs.inspection_spatial, inputs.inspection_verification, notes)
    if insp.get("processing_status") not in (None, inspection.perception.status.value):
        raise EvidenceError("INVALID_INSPECTION_METADATA", "Inspection processing status disagrees with its perception.")
    # Spatial configuration compatibility (Phase 2 slot tolerances must be the ones used for the model).
    try:
        spatial_config = load_spatial_config(inputs.spatial_config)
    except SpatialError as exc:
        raise EvidenceError("CONFIGURATION_MISMATCH", "Spatial configuration is invalid.") from exc
    # Terminal slot model: integrity, Golden Reference identity/version and evidence binding.
    try:
        sdata, _ = _read(inputs.slot_model, "INVALID_REFERENCE_METADATA", "Terminal slot model", MAX_EVIDENCE_BYTES)
        if sdata.get("schema_version") != "panelsight.terminal_slots.v1":
            raise EvidenceError("UNSUPPORTED_SCHEMA", "Terminal slot model schema is unsupported.")
        model = TerminalSlotModel.model_validate(sdata)
        check_reference(model, None)
    except EvidenceError:
        raise
    except (IntegrityError, ValidationError, ValueError, TypeError) as exc:
        raise EvidenceError("INTEGRITY_FAILURE", "Terminal slot model is invalid or modified.") from exc
    if model.reference.reference_id != ref_id:
        raise EvidenceError("REFERENCE_IDENTITY_MISMATCH", "Terminal slot model belongs to a different Golden Reference.")
    try:
        check_reference(model, (ref_id, str(version)))
    except ReferenceMismatchError as exc:
        raise EvidenceError("REFERENCE_VERSION_MISMATCH", "Terminal slot model belongs to a different reference version.") from exc
    rs = reference.spatial
    if (model.reference.perception_sha256 != rs.source.perception_sha256 or model.source != rs.source or
            model.reference.spatial_sha256 != rs.content_sha256() or model.reference.image_sha256 != ref_canonical):
        raise EvidenceError("EVIDENCE_BINDING_MISMATCH", "Terminal slot model is not bound to the reference perception and spatial evidence.")
    bound_model = _get(insp, "golden_reference", "slot_model_sha256")
    if bound_model is not None and bound_model != model.model_sha256:
        raise EvidenceError("EVIDENCE_BINDING_MISMATCH", "Inspection is bound to a different terminal slot model.")
    if not (model.config_sha256 == rs.config_sha256 == inspection.spatial.config_sha256 == spatial_config.sha256()):
        raise EvidenceError("CONFIGURATION_MISMATCH", "Reference, inspection and slot-model spatial configurations differ.")
    known_devices = {d.obs_id for d in [*reference.perception.devices, *reference.perception.partial_devices]}
    if {d.reference_device_obs_id for d in model.devices} | {e.reference_device_obs_id for e in model.excluded_devices} != known_devices:
        raise EvidenceError("EVIDENCE_BINDING_MISMATCH", "Slot model does not account for every reference device.")
    attestations = _attestations(inputs.absence_attestations, inspection, model, ref_id, str(version),
                                 extra_attestation_targets)
    insp_digest = sha256_bytes(insp_raw) if insp_raw is not None else sha256_bytes(
        json.dumps(insp, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    return ValidatedEvidence(reference, inspection, model, spatial_config, digest, digest_verified, insp_digest,
                             attestations, notes)


def _attestations(values, inspection: SideEvidence, model: TerminalSlotModel, ref_id: str, version: str,
                  extra_targets: frozenset[str] = frozenset()):
    out: dict[tuple[str, str], AbsenceAttestation] = {}
    slot_ids = {s.slot_id for d in model.devices for s in d.slots()} | set(extra_targets)
    keys = {d.reference_device_key for d in model.devices}
    w, h = inspection.image.width, inspection.image.height
    for value in list(values or ())[:2048]:
        try:
            data = value.model_dump(mode="json") if hasattr(value, "model_dump") else copy.deepcopy(dict(value))
            if isinstance(data.get("region_px"), list):
                data["region_px"] = tuple(data["region_px"])
            att = AbsenceAttestation.model_validate(data)
        except (ValidationError, TypeError, ValueError) as exc:
            raise EvidenceError("INVALID_ATTESTATION", "Absence attestation is malformed.") from exc
        if not att.verify_integrity():
            raise EvidenceError("INVALID_ATTESTATION", "Absence attestation digest does not match its content.")
        if (att.inspection_id != inspection.metadata.get("inspection_id") or
                att.inspection_image_sha256 != inspection.canonical_sha256 or
                att.inspection_perception_sha256 != inspection.spatial.source.perception_sha256 or
                att.reference_id != ref_id or att.reference_version != version or
                att.reference_model_sha256 != model.model_sha256):
            raise EvidenceError("EVIDENCE_BINDING_MISMATCH", "Absence attestation is bound to other evidence.")
        valid_target = att.target_id in slot_ids if att.kind == "ferrule_slot" else att.target_id in keys
        if not valid_target:
            raise EvidenceError("INVALID_ATTESTATION", "Absence attestation references an unknown target.")
        if att.region_px[2] > w or att.region_px[3] > h:
            raise EvidenceError("INVALID_ATTESTATION", "Absence attestation region exceeds the inspection image.")
        key = (att.kind, att.target_id)
        if key in out:
            raise EvidenceError("INVALID_ATTESTATION", "Duplicate absence attestation for one target.")
        out[key] = att
    return dict(sorted(out.items()))
