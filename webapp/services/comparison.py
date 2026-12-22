"""Read-only evidence validation and versioned Phase 4 result publication."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import hashlib
import json
import logging
from pathlib import Path
import uuid

from django.conf import settings
from django.db import transaction
from django.db.models import OuterRef, Q, Subquery
from django.utils import timezone

from comparison_engine import ComparisonConfig, ComparisonEngine, ComparisonOptions, ComparisonResult as ResultModel, load_config
from comparison_engine.engine import fingerprint
from comparison_engine.exceptions import EvidenceError
from comparison_engine.schemas import EvidenceInfo
from hierarchical_comparison import (HierarchicalComparisonEngine, ComparisonInputs, is_hierarchical_evidence,
                                     HierarchicalComparisonResult)
from hierarchical_comparison.schemas import IdentityInfo
from .reporting import parse_report, report_columns
from ..models import ComparisonResult, GoldenReference, Inspection, Project
from .storage import reference_path, write_bytes
from ..observability import measured

logger = logging.getLogger(__name__)
MAX_METADATA_BYTES = 25 * 1024 * 1024
MAX_IMAGE_BYTES = 60 * 1024 * 1024
CLAIM_DURATION = timedelta(minutes=15)


class ComparisonPersistenceError(RuntimeError):
    """A comparison could not be published safely."""


class ComparisonBusy(ComparisonPersistenceError):
    """Another worker currently owns this inspection's comparison claim."""


@dataclass(frozen=True)
class ReferenceEvidence:
    metadata_bytes: bytes
    image_bytes: bytes
    metadata_sha256: str
    class_folder: Path
    metadata: dict


@dataclass(frozen=True)
class InspectionEvidence:
    metadata_bytes: bytes
    image_bytes: bytes


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _engine() -> ComparisonEngine:
    path = getattr(settings, "PANELSIGHT_COMPARISON_CONFIG", None)
    return ComparisonEngine(load_config(path) if path else ComparisonConfig())


def _device_name_options(inspection: Inspection) -> dict:
    # Historical inspections retain their original comparison behavior.
    return {"registered_device_name": inspection.golden_reference.registered_name} if inspection.panel_batch_id else {}


def _hierarchical_result(inspection, ref, evidence, options, revision=1, force=False):
    """Route bound evidence to the appropriate deterministic hierarchical engine."""
    from .phase4 import reference_label_errors
    from .phase5 import comparison_extras, signature_sha, wiring_config
    from ..models import AbsenceAttestationRecord
    from hierarchical_comparison import ConfigurationError
    try:
        engine = HierarchicalComparisonEngine(getattr(settings, "PANELSIGHT_HIERARCHICAL_COMPARISON_CONFIG", None), wiring_config())
    except (ConfigurationError, OSError, ValueError):
        engine = HierarchicalComparisonEngine()
        return _bind_hierarchical(engine.error_result("CONFIGURATION_MISMATCH", "Comparison configuration could not be loaded."),
                                  inspection, ref, evidence, options, revision, force)
    rp, ip = ref.metadata.get("phase4") or {}, json.loads(evidence.metadata_bytes).get("phase4") or {}
    binding = (json.loads(evidence.metadata_bytes).get("golden_reference") or {})
    errors = reference_label_errors(ref.metadata["perception"])
    # Signed Phase 5 references carry unresolved labels explicitly for the comparator to review.
    if errors and not signature_sha(ref.metadata):
        result = engine.error_result("INVALID_REFERENCE_METADATA", "Golden Reference device labels require approval.")
    elif not all(rp.get(k) for k in ("spatial", "slot_model", "spatial_config")) or not ip.get("spatial"):
        result = engine.error_result("MISSING_EVIDENCE", "Phase 4 evidence is missing. Create a new approved reference.")
    elif (binding.get("slot_model_sha256") != rp["slot_model"].get("model_sha256") or
          ip.get("spatial_config_sha256") != (rp["spatial"].get("config_sha256"))):
        result = engine.error_result("EVIDENCE_BINDING_MISMATCH", "Inspection spatial or slot binding differs from its reference.")
    elif (ref.metadata.get("phase5") is not None and
          (not signature_sha(ref.metadata) or binding.get("wiring_signature_sha256") != signature_sha(ref.metadata))):
        result = engine.error_result("EVIDENCE_BINDING_MISMATCH", "Inspection wiring signature binding differs from its reference.")
    else:
        attestations = list(AbsenceAttestationRecord.objects.filter(inspection=inspection)
                            .order_by("kind", "target_id").values_list("payload", flat=True))
        extras = comparison_extras(ref.metadata, inspection)
        result = engine.compare(ComparisonInputs(ref.metadata_bytes, evidence.metadata_bytes, ref.image_bytes,
            evidence.image_bytes, rp["spatial"], ip["spatial"], rp["slot_model"], rp.get("verification"),
            ip.get("verification"), attestations, ref.metadata_sha256, rp["spatial_config"],
            extras["wiring_signature"], extras["absence_verification"]))
    return _bind_hierarchical(result, inspection, ref, evidence, options, revision, force)


def _bind_hierarchical(result, inspection, ref, evidence, options, revision, force):
    # Include the algorithm and all exact evidence, including invalid inputs, in the application identity.
    base = {"algorithm": result.algorithm_version, "config": result.config_sha256,
            "reference": ref.metadata_sha256, "inspection": _sha(evidence.metadata_bytes),
            "reference_image": _sha(ref.image_bytes), "inspection_image": _sha(evidence.image_bytes),
            "engine": result.fingerprint, "options": options.model_dump(mode="json", exclude={"revision"}),
            "inspection_id": str(inspection.id), "revision": revision if force else None}
    def digest(value):
        return _sha(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())
    selected_revision = revision if force else 1
    key = digest(base)
    if not force and inspection.current_comparison_id:
        current = ComparisonResult.objects.filter(pk=inspection.current_comparison_id, inspection=inspection).values(
            "fingerprint", "revision").first()
        if current and current["fingerprint"] == digest({**base, "revision": current["revision"]}):
            key, selected_revision = current["fingerprint"], current["revision"]
    identity = IdentityInfo(golden_reference_id=str(inspection.golden_reference_id),
        golden_reference_version=ref.metadata.get("version", 1), project_id=str(inspection.project.id),
        device_class=inspection.device_class, inspection_id=str(inspection.id),
        panel_id=inspection.panel_id, attempt_number=inspection.attempt_number)
    data = result.to_dict()
    data.update(comparison_id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"panelsight:hierarchical:{key}")),
                fingerprint=key, identity=identity.model_dump(mode="json"), revision=selected_revision)
    return parse_report(data)


def _routed_compare(inspection, ref, evidence, engine, options, *, revision=1, force=False):
    if is_hierarchical_evidence(ref.metadata_bytes, evidence.metadata_bytes):
        im = json.loads(evidence.metadata_bytes)
        if (ref.metadata.get("metadata_schema_version") != "panelsight.golden_reference.v2" or
                im.get("metadata_schema_version") != "panelsight.inspection.v2"):
            return engine.error_result("UNSUPPORTED_SCHEMA", "Reference and inspection schemas are incompatible.",
                                       ref.metadata_bytes, evidence.metadata_bytes, options)
        return _hierarchical_result(inspection, ref, evidence, options, revision, force)
    return engine.compare(ref.metadata_bytes, evidence.metadata_bytes, ref.image_bytes, evidence.image_bytes, options,
                          **_device_name_options(inspection))


def _contained(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise EvidenceError("MISSING_EVIDENCE", "A stored evidence path is invalid.")
    root = root.resolve()
    path = (root / relative).resolve()
    if root not in path.parents:
        raise EvidenceError("MISSING_EVIDENCE", "A stored evidence path escapes its evidence folder.")
    return path


def _read(path: Path, what: str, limit: int = MAX_IMAGE_BYTES) -> bytes:
    try:
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise EvidenceError("MISSING_EVIDENCE", f"{what} exceeds the evidence size limit.")
        return data
    except OSError as exc:
        raise EvidenceError("MISSING_EVIDENCE", f"{what} is missing or unreadable.") from exc


def _json(raw: bytes, code: str, what: str) -> dict:
    def reject(value):
        raise ValueError("Non-finite JSON value")
    try:
        data = json.loads(raw.decode("utf-8"), parse_constant=reject)
    except (UnicodeDecodeError, ValueError) as exc:
        raise EvidenceError(code, f"{what} is not valid JSON.") from exc
    if not isinstance(data, dict):
        raise EvidenceError(code, f"{what} is not a JSON object.")
    return data


def _supporting_images(folder: Path, paths: dict, hashes: dict, role: str) -> None:
    for path, key in paths.items():
        expected = hashes.get(key)
        if not expected or _sha(_read(_contained(folder, path), f"{role} supporting image")) != expected:
            raise EvidenceError("IMAGE_HASH_MISMATCH", f"{role} source or annotation integrity check failed.")


def validate_reference_integrity(reference: GoldenReference) -> ReferenceEvidence:
    """Validate the exact historical reference, including references in archived projects."""
    project = reference.project
    folder = reference_path(project.name, str(project.folder_id), reference.device_class, str(reference.id)).resolve()
    root = Path(settings.REFERENCE_ROOT).resolve()
    try:
        paths = {}
        for field in ("image_path", "cropped_image_path", "annotated_image_path", "metadata_path"):
            path = _contained(root, getattr(reference, field))
            path.relative_to(folder)
            paths[field] = path
    except ValueError as exc:
        raise EvidenceError("MISSING_EVIDENCE", "Golden Reference evidence is outside its class folder.") from exc
    raw = _read(paths["metadata_path"], "Golden Reference metadata", MAX_METADATA_BYTES)
    image = _read(paths["cropped_image_path"], "Golden Reference canonical image")
    metadata = _json(raw, "INVALID_REFERENCE_METADATA", "Golden Reference metadata")
    if metadata != reference.metadata or metadata.get("original_perception") != reference.original_metadata:
        raise EvidenceError("INVALID_REFERENCE_METADATA", "Golden Reference file and database records differ.")
    if (metadata.get("golden_reference_id") != str(reference.id) or
            metadata.get("version", 1) != reference.version or
            (metadata.get("project") or {}).get("id") != str(reference.project_id) or
            (metadata.get("device_class") or {}).get("name") != reference.device_class):
        raise EvidenceError("REFERENCE_IDENTITY_MISMATCH", "Golden Reference identity is inconsistent.")
    hashes = metadata.get("image_hashes") or {}
    if _sha(image) != hashes.get("canonical_sha256"):
        raise EvidenceError("IMAGE_HASH_MISMATCH", "Golden Reference canonical image integrity check failed.")
    _supporting_images(folder, {
        str(paths["image_path"].relative_to(folder)): "source_sha256",
        str(paths["annotated_image_path"].relative_to(folder)): "annotated_sha256",
    }, hashes, "Golden Reference")
    return ReferenceEvidence(raw, image, _sha(raw), folder, metadata)


def load_inspection_evidence(inspection: Inspection, ref: ReferenceEvidence) -> InspectionEvidence:
    """Check the submitted file against its database record and exact reference binding."""
    folder = ref.class_folder
    raw = _read(_contained(folder, inspection.metadata_path), "Inspection metadata", MAX_METADATA_BYTES)
    image = _read(_contained(folder, inspection.image_path), "Inspection canonical image")
    metadata = _json(raw, "INVALID_INSPECTION_METADATA", "Inspection metadata")
    checks = (
        (metadata == inspection.metadata, "Inspection metadata file and database record differ."),
        (metadata.get("inspection_id") == str(inspection.id), "Inspection identity is inconsistent."),
        (metadata.get("perception") == inspection.perception, "Reviewed perception differs from the database."),
        (metadata.get("original_perception") == inspection.original_perception, "Original perception differs from the database."),
        ((metadata.get("corrections") or []) == inspection.corrections, "Correction audit differs from the database."),
        (metadata.get("panel_id") == inspection.panel_id, "Panel ID differs from the database."),
        (metadata.get("attempt") == inspection.attempt_number, "Attempt differs from the database."),
        ((metadata.get("project") or {}).get("id") == str(inspection.golden_reference.project_id), "Project identity differs."),
        ((metadata.get("device_class") or {}).get("name") == inspection.golden_reference.device_class, "Device Class differs."),
        (metadata.get("processing_status") == inspection.processing_status, "Processing status differs."),
    )
    for ok, message in checks:
        if not ok:
            raise EvidenceError("INVALID_INSPECTION_METADATA", message)
    binding = metadata.get("golden_reference") or {}
    if binding.get("id") != str(inspection.golden_reference_id):
        raise EvidenceError("REFERENCE_IDENTITY_MISMATCH", "Inspection is bound to a different Golden Reference.")
    if binding.get("version") != ref.metadata.get("version", 1):
        raise EvidenceError("REFERENCE_VERSION_MISMATCH", "The Golden Reference version has changed.")
    if (binding.get("metadata_sha256") != inspection.reference_metadata_sha256 or
            ref.metadata_sha256 != inspection.reference_metadata_sha256 or
            binding.get("image_sha256") != inspection.reference_image_sha256 or
            inspection.reference_image_sha256 != (ref.metadata.get("image_hashes") or {}).get("canonical_sha256")):
        raise EvidenceError("REFERENCE_HASH_MISMATCH", "Golden Reference evidence differs from the submitted binding.")
    hashes = metadata.get("image_hashes") or {}
    if _sha(image) != hashes.get("canonical_sha256"):
        raise EvidenceError("IMAGE_HASH_MISMATCH", "Inspection canonical image integrity check failed.")
    _supporting_images(folder, {inspection.source_image_path: "source_sha256",
                                inspection.annotated_image_path: "annotated_sha256"}, hashes, "Inspection")
    return InspectionEvidence(raw, image)


def _prepare(inspection: Inspection):
    try:
        ref = validate_reference_integrity(inspection.golden_reference)
        return ref, load_inspection_evidence(inspection, ref)
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise EvidenceError("INVALID_INSPECTION_METADATA", "Evidence metadata has an invalid structure.") from exc


def run_comparison(inspection: Inspection, *, options: ComparisonOptions | None = None,
                   engine: ComparisonEngine | None = None) -> tuple[ResultModel, Path | None]:
    """Compare one exact inspection without writing any files or database rows."""
    engine, options = engine or _engine(), options or ComparisonOptions()
    folder = reference_path(inspection.project.name, str(inspection.project.folder_id),
                            inspection.device_class, str(inspection.golden_reference_id))
    try:
        ref, evidence = _prepare(inspection)
    except EvidenceError as exc:
        return engine.error_result(exc.code, exc.message, inspection.golden_reference.metadata,
                                   inspection.metadata, options, exc.details), folder if folder.is_dir() else None
    try:
        result = _routed_compare(inspection, ref, evidence, engine, options)
    except Exception:
        logger.exception("Comparison failed for inspection %s", inspection.id)
        result = engine.error_result("COMPARISON_INTERNAL_ERROR", "Comparison execution failed.",
                                     ref.metadata_bytes, evidence.metadata_bytes, options)
    return result, ref.class_folder


def _claim(inspection_id):
    token = uuid.uuid4()
    now = timezone.now()
    claimed = Inspection.objects.filter(pk=inspection_id).filter(
        Q(comparison_claim__isnull=True) | Q(comparison_claim_until__isnull=True) | Q(comparison_claim_until__lt=now)
    ).update(comparison_claim=token, comparison_claim_until=now + CLAIM_DURATION)
    if not claimed:
        if not Inspection.objects.filter(pk=inspection_id).exists():
            raise Inspection.DoesNotExist
        raise ComparisonBusy("Comparison is already running for this inspection.")
    return token


def _select_current(inspection_id, record, token):
    updated = Inspection.objects.filter(pk=inspection_id, comparison_claim=token).update(
        current_comparison=record, comparison_status=record.status)
    if not updated:
        raise ComparisonBusy("The comparison claim expired before publication.")


def _annotation_bytes(report, inspection, folder):
    import cv2
    from hierarchical_comparison import render_comparison
    image = _read(_contained(folder, inspection.image_path), "Inspection canonical image")
    if _sha(image) != report.evidence.inspection_image_sha256:
        raise ComparisonPersistenceError("The annotation source failed its integrity check.")
    ok, encoded = cv2.imencode(".png", render_comparison(report, image))
    if not ok:
        raise ComparisonPersistenceError("The comparison annotation could not be encoded.")
    return encoded.tobytes()


def _ensure_annotation(record, folder, token, export):
    report = parse_report(record.result)
    if not isinstance(report, HierarchicalComparisonResult) or report.status.value == "ERROR":
        return
    try:
        if record.annotation_path and _sha(_read(_contained(folder, record.annotation_path), "Comparison annotation")) == record.annotation_sha256:
            return
    except EvidenceError:
        pass
    if not export:
        raise ComparisonPersistenceError("The stored comparison annotation cannot be verified.")
    data = _annotation_bytes(report, record.inspection, folder)
    path = _contained(folder, f"Comparisons/{record.inspection_id}/{record.fingerprint}_{uuid.uuid4().hex}.png")
    write_bytes(path, data)
    try:
        with transaction.atomic():
            if not Inspection.objects.filter(pk=record.inspection_id, comparison_claim=token).update(comparison_claim=token):
                raise ComparisonBusy("The comparison claim expired before annotation recovery.")
            record.annotation_path = path.relative_to(folder.resolve()).as_posix()
            record.annotation_sha256 = _sha(data)
            record.save(update_fields=["annotation_path", "annotation_sha256"])
    except Exception:
        path.unlink(missing_ok=True)
        raise


def _verify_report(record, folder, token, *, export):
    """Restore a lost report from its hash-verified database copy without overwriting files."""
    try:
        payload = (parse_report(record.result).to_json() + "\n").encode("utf-8")
    except ValueError as exc:
        raise ComparisonPersistenceError("The stored comparison record is invalid.") from exc
    if _sha(payload) != record.result_sha256:
        raise ComparisonPersistenceError("The stored comparison record failed its integrity check.")
    if not record.result_path:
        if record.status == "ERROR":
            return
        raise ComparisonPersistenceError("The stored comparison report has no registered file.")
    try:
        if _sha(_read(_contained(folder, record.result_path), "Comparison report", MAX_METADATA_BYTES)) == record.result_sha256:
            _ensure_annotation(record, folder, token, export)
            return
    except EvidenceError:
        pass
    if not export:
        raise ComparisonPersistenceError("The stored comparison report cannot be verified.")
    path = _contained(folder, f"Comparisons/{record.inspection_id}/{record.fingerprint}_{uuid.uuid4().hex}.json")
    created = False
    try:
        write_bytes(path, payload)
        created = True
        with transaction.atomic():
            if not Inspection.objects.filter(pk=record.inspection_id, comparison_claim=token).update(comparison_claim=token):
                raise ComparisonBusy("The comparison claim expired before report recovery.")
            record.result_path = path.relative_to(folder).as_posix()
            record.save(update_fields=["result_path"])
        _ensure_annotation(record, folder, token, export)
    except Exception as exc:
        if created:
            path.unlink(missing_ok=True)
        raise ComparisonPersistenceError("The stored comparison report could not be restored.") from exc


def _persist(inspection, result, folder, token, revision, *, export=True):
    """Publish a unique file and its database record, compensating on failed commits."""
    result = parse_report({**result.to_dict(), "revision": revision})
    cols = report_columns(result)
    payload = (result.to_json() + "\n").encode("utf-8")
    path = None
    created_files = []
    rel = ""
    annotation_rel = annotation_hash = ""
    try:
        if export and folder is not None:
            if not folder.is_dir():
                raise OSError("Comparison class folder is unavailable.")
            path = _contained(folder, f"Comparisons/{inspection.id}/{result.fingerprint}_{uuid.uuid4().hex}.json")
            write_bytes(path, payload)
            created_files.append(path)
            rel = path.relative_to(folder.resolve()).as_posix()
            if isinstance(result, HierarchicalComparisonResult) and result.status.value != "ERROR":
                annotation = _annotation_bytes(result, inspection, folder)
                annotation_path = path.with_suffix(".png")
                write_bytes(annotation_path, annotation)
                created_files.append(annotation_path)
                annotation_rel = annotation_path.relative_to(folder.resolve()).as_posix()
                annotation_hash = _sha(annotation)
        with transaction.atomic():
            # A write first also serializes publication on SQLite.
            if not Inspection.objects.filter(pk=inspection.pk, comparison_claim=token).update(comparison_claim=token):
                raise ComparisonBusy("The comparison claim expired before publication.")
            record = ComparisonResult.objects.create(
                id=result.comparison_id, inspection=inspection, golden_reference_id=inspection.golden_reference_id,
                status=result.status.value, schema_version=result.schema_version, algorithm_version=result.algorithm_version,
                config_version=result.config_version, config_digest=cols["config"],
                reference_evidence_sha256=cols["reference_evidence"],
                inspection_evidence_sha256=cols["inspection_evidence"],
                fingerprint=result.fingerprint, revision=revision, result=result.to_dict(), result_path=rel,
                annotation_path=annotation_rel, annotation_sha256=annotation_hash,
                result_sha256=_sha(payload), duration_ms=cols["duration"])
            _select_current(inspection.pk, record, token)
        return record
    except Exception as exc:
        for created in created_files:
            created.unlink(missing_ok=True)
        if isinstance(exc, ComparisonBusy):
            raise
        raise ComparisonPersistenceError("Comparison publication failed.") from exc


def _publish_routed(inspection, ref, evidence, engine, options, revision, force, token, export):
    try:
        result = _routed_compare(inspection, ref, evidence, engine, options, revision=revision, force=force)
    except Exception:
        logger.exception("Comparison failed for inspection %s", inspection.id)
        result = engine.error_result("COMPARISON_INTERNAL_ERROR", "Comparison execution failed.",
                                     ref.metadata_bytes, evidence.metadata_bytes, options)
    existing = ComparisonResult.objects.filter(inspection=inspection, fingerprint=result.fingerprint).first()
    if existing:
        _verify_report(existing, ref.class_folder, token, export=export)
        _select_current(inspection.pk, existing, token)
        return parse_report(existing.result)
    record = _persist(inspection, result, ref.class_folder, token, revision, export=export)
    return parse_report(record.result)


@measured("comparison")
def compare_inspection(inspection_id, *, new_revision: bool = False, options: ComparisonOptions | None = None,
                       export: bool = True, engine: ComparisonEngine | None = None) -> ResultModel:
    """Compare once per evidence/configuration fingerprint and retain every published revision."""
    token = _claim(inspection_id)
    try:
        inspection = Inspection.objects.select_related("golden_reference__project").get(pk=inspection_id)
        revision = (ComparisonResult.objects.filter(inspection=inspection).order_by("-revision")
                    .values_list("revision", flat=True).first() or 0) + 1
        options = options or ComparisonOptions()
        if new_revision:
            options = options.model_copy(update={"revision": revision})
        try:
            engine = engine or _engine()
        except (OSError, ValueError):
            engine = ComparisonEngine()
            result = engine.error_result("COMPARISON_INTERNAL_ERROR", "Comparison configuration could not be loaded.",
                                         inspection.golden_reference.metadata, inspection.metadata, options)
            folder = None
        else:
            try:
                ref, evidence = _prepare(inspection)
            except EvidenceError as exc:
                folder = reference_path(inspection.project.name, str(inspection.project.folder_id),
                                        inspection.device_class, str(inspection.golden_reference_id))
                result = engine.error_result(exc.code, exc.message, inspection.golden_reference.metadata,
                                             inspection.metadata, options, exc.details)
                folder = folder if folder.is_dir() else None
            else:
                if is_hierarchical_evidence(ref.metadata_bytes, evidence.metadata_bytes):
                    return _publish_routed(inspection, ref, evidence, engine, options, revision, new_revision, token, export)
                info = EvidenceInfo(reference_metadata_sha256=ref.metadata_sha256,
                                    reference_image_sha256=_sha(ref.image_bytes),
                                    inspection_metadata_sha256=_sha(evidence.metadata_bytes),
                                    inspection_image_sha256=_sha(evidence.image_bytes))
                key = fingerprint(str(inspection.id), info, engine.config, options)
                existing = ComparisonResult.objects.filter(inspection=inspection, fingerprint=key).first()
                if existing:
                    try:
                        _verify_report(existing, ref.class_folder, token, export=export)
                    except ComparisonPersistenceError:
                        result = engine.error_result("COMPARISON_INTERNAL_ERROR", "Comparison report could not be restored.",
                                                     ref.metadata_bytes, evidence.metadata_bytes, options)
                        folder = None
                    else:
                        _select_current(inspection.pk, existing, token)
                        return parse_report(existing.result)
                else:
                    try:
                        result = engine.compare(ref.metadata_bytes, evidence.metadata_bytes, ref.image_bytes, evidence.image_bytes,
                                                options, **_device_name_options(inspection))
                    except Exception:
                        logger.exception("Comparison engine failed for inspection %s", inspection.id)
                        result = engine.error_result("COMPARISON_INTERNAL_ERROR", "Comparison execution failed.",
                                                     ref.metadata_bytes, evidence.metadata_bytes, options)
                    folder = ref.class_folder
        existing = ComparisonResult.objects.filter(inspection=inspection, fingerprint=result.fingerprint).first()
        if existing:
            _select_current(inspection.pk, existing, token)
            return parse_report(existing.result)
        try:
            record = _persist(inspection, result, folder, token, revision, export=export)
        except ComparisonBusy:
            raise
        except ComparisonPersistenceError:
            # Preserve a retryable error in the database if only file publication failed.
            if not export or folder is None:
                raise
            error = engine.error_result("COMPARISON_INTERNAL_ERROR", "Comparison report could not be published.",
                                        inspection.golden_reference.metadata, inspection.metadata, options)
            record = ComparisonResult.objects.filter(inspection=inspection, fingerprint=error.fingerprint).first()
            if record:
                _select_current(inspection.pk, record, token)
            else:
                record = _persist(inspection, error, None, token, revision, export=False)
        return parse_report(record.result)
    finally:
        Inspection.objects.filter(pk=inspection_id, comparison_claim=token).update(
            comparison_claim=None, comparison_claim_until=None)


def compare_inspection_safely(inspection_id) -> str:
    """Run after submission commits. A comparison failure never changes submitted evidence."""
    try:
        return compare_inspection(inspection_id).status.value
    except Exception:
        logger.exception("Comparison failed for inspection %s", inspection_id)
        try:
            from .comparison_policy import RECOMPARISON, record_policy_current
            inspection = Inspection.objects.select_related("current_comparison").filter(pk=inspection_id).first()
            if inspection and inspection.current_comparison_id and not record_policy_current(inspection.current_comparison):
                return RECOMPARISON
            return inspection.comparison_status if inspection else "PENDING_COMPARISON"
        except Exception:
            return "PENDING_COMPARISON"


def pending_inspections(include_errors: bool = False):
    statuses = [Inspection.ComparisonStatus.PENDING]
    if include_errors:
        statuses.append(Inspection.ComparisonStatus.ERROR)
    return Inspection.objects.filter(comparison_status__in=statuses).order_by("submitted_at", "id")


def latest_comparison(inspection: Inspection) -> ComparisonResult | None:
    inspection.refresh_from_db(fields=["current_comparison"])
    return inspection.current_comparison


def panel_overview(project: Project, panel_id: str) -> dict:
    """Summarize the latest submitted attempt per registered class."""
    from inspection_engine.quality_policy import panel_decision
    from .panel_results import batch_completion_state, current_panel_scope
    from .review import _current_headers
    from .comparison_policy import RECOMPARISON, current_policy
    scope = current_panel_scope(project, panel_id)
    if scope.filter(panel_batch_id__isnull=False).exists():
        headers, invalid = _current_headers(scope)
        devices = [{"device_class": i.device_class, "golden_reference_id": str(i.golden_reference_id),
                    "inspection_id": str(i.id), "attempt_number": i.attempt_number,
                    "comparison_status": ("ERROR" if i.id in invalid else RECOMPARISON if i.id in headers and
                        not current_policy(headers[i.id]) else i.comparison_status)}
                   for i in scope.select_related("golden_reference")]
        states = [d["comparison_status"] for d in devices]
        if batch_state := batch_completion_state(scope):
            states.append(batch_state)
        return {"project_id": str(project.id), "panel_id": panel_id, "devices": devices,
                "panel_status": panel_decision(states)}
    devices = []
    latest = Inspection.objects.filter(golden_reference_id=OuterRef("pk"), panel_id=panel_id).order_by("-attempt_number")
    refs = GoldenReference.objects.filter(project=project).annotate(
        latest_id=Subquery(latest.values("id")[:1]), latest_attempt=Subquery(latest.values("attempt_number")[:1]),
        latest_status=Subquery(latest.values("comparison_status")[:1])).order_by("device_class")
    refs = list(refs)
    headers, invalid = _current_headers(Inspection.objects.filter(id__in=[r.latest_id for r in refs if r.latest_id]))
    invalid = set(invalid)
    for ref in refs:
        devices.append({"device_class": ref.device_class, "golden_reference_id": str(ref.id),
                        "inspection_id": str(ref.latest_id) if ref.latest_id else None,
                        "attempt_number": ref.latest_attempt,
                        "comparison_status": ("ERROR" if ref.latest_id in invalid else RECOMPARISON
                            if ref.latest_id in headers and not current_policy(headers[ref.latest_id])
                            else ref.latest_status or "NOT_INSPECTED")})
    states = {d["comparison_status"] for d in devices}
    status = "NO_REFERENCES" if not states else panel_decision(states)
    return {"project_id": str(project.id), "panel_id": panel_id, "panel_status": status, "devices": devices}
