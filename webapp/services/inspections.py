"""Phase 3 reference validation, attempt allocation, and permanent inspection publication."""
from __future__ import annotations
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import shutil
import uuid
from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone as django_timezone
from inspection_engine import load_settings
from inspection_engine.schemas import ProcessingStatus
from ..models import GoldenReference, Inspection, InspectionDraft, InspectionSequence, Project
from inspection_engine.redaction import redact
from .perception import inspect_hierarchical_bytes, inspect_bytes
from .hierarchy import is_hierarchical, parse_perception, structural_errors, validate_reviewed
from .storage import draft_path, reference_file, reference_path, safe_folder_name, write_bytes
from ..observability import measured

class ReferenceUnavailable(ValueError):
    pass

@dataclass(frozen=True)
class ReferenceBinding:
    reference: GoldenReference
    metadata: dict
    metadata_sha256: str
    image_sha256: str
    version: int
    canonical_path: object
    metadata_path: object

def validate_reference(reference: GoldenReference, project: Project | None = None) -> ReferenceBinding:
    """Validate the exact submitted reference and its on-disk evidence, without exposing labels."""
    if reference.project.is_archived:
        raise ReferenceUnavailable("The selected project has been archived.")
    if project is not None and (reference.project_id != project.id or project.is_archived):
        raise ReferenceUnavailable("The Golden Reference does not belong to the selected active project.")
    try:
        source_path = reference_file(reference.image_path)
        canonical_path = reference_file(reference.cropped_image_path)
        annotation_path = reference_file(reference.annotated_image_path)
        metadata_path = reference_file(reference.metadata_path)
        class_folder = reference_path(reference.project.name, str(reference.project.folder_id),
                                      reference.device_class, str(reference.id)).resolve()
        source_path.resolve().relative_to(class_folder)
        canonical_path.resolve().relative_to(class_folder)
        annotation_path.resolve().relative_to(class_folder)
        metadata_path.resolve().relative_to(class_folder)
        source_bytes = source_path.read_bytes()
        image_bytes = canonical_path.read_bytes()
        annotation_bytes = annotation_path.read_bytes()
        metadata_bytes = metadata_path.read_bytes()
        metadata = json.loads(metadata_bytes.decode("utf-8"))
        if metadata != reference.metadata:
            raise ReferenceUnavailable("Golden Reference metadata and stored record do not match.")
        expected_schema = ("panelsight.golden_reference.v2" if is_hierarchical(metadata.get("perception"))
                           else "panelsight.golden_reference.v1")
        if metadata.get("metadata_schema_version") != expected_schema:
            raise ReferenceUnavailable("Golden Reference metadata version is unsupported.")
        if metadata.get("golden_reference_id") != str(reference.id):
            raise ReferenceUnavailable("Golden Reference identity is inconsistent.")
        if metadata.get("project", {}).get("id") != str(reference.project_id):
            raise ReferenceUnavailable("Golden Reference project identity is inconsistent.")
        if reference.reference_group_id:
            group = reference.reference_group
            expected_group = {"id": str(group.pk), "project_id": str(reference.project_id),
                              "source_panel_id": group.panel_id, "vertical_id": group.vertical_id,
                              "device_name": reference.device_class}
            if group.project_id != reference.project_id or metadata.get("reference_group") != expected_group:
                raise ReferenceUnavailable("Golden Reference vertical identity is inconsistent.")
        if metadata.get("device_class", {}).get("name") != reference.device_class:
            raise ReferenceUnavailable("Golden Reference Device Class is inconsistent.")
        expected_image_hash = metadata.get("image_hashes", {}).get("canonical_sha256")
        image_sha256 = hashlib.sha256(image_bytes).hexdigest()
        if not expected_image_hash or image_sha256 != expected_image_hash:
            raise ReferenceUnavailable("Golden Reference image integrity check failed.")
        expected_hashes = metadata.get("image_hashes", {})
        if (hashlib.sha256(source_bytes).hexdigest() != expected_hashes.get("source_sha256") or
                hashlib.sha256(annotation_bytes).hexdigest() != expected_hashes.get("annotated_sha256")):
            raise ReferenceUnavailable("Golden Reference source or annotation integrity check failed.")
        if metadata.get("original_perception") != reference.original_metadata:
            raise ReferenceUnavailable("Golden Reference original perception is inconsistent.")
        perception = parse_perception(metadata["perception"])
        original = parse_perception(metadata["original_perception"])
        if is_hierarchical(metadata["perception"]):
            validate_reviewed(metadata["original_perception"], metadata["perception"], metadata.get("corrections", []))
            if structural_errors(perception):
                raise ReferenceUnavailable("Golden Reference contains invalid device evidence.")
        if (not perception.image or not original.image or perception.image.sha256 != image_sha256 or
                original.image.sha256 != image_sha256 or perception.inspection_id != original.inspection_id or
                (perception.image.original_width, perception.image.original_height) !=
                (original.image.original_width, original.image.original_height)):
            raise ReferenceUnavailable("Golden Reference perception is not bound to its canonical image.")
        version = int(metadata.get("version", 1))
        if version < 1 or version != reference.version:
            raise ReferenceUnavailable("Golden Reference version is invalid.")
        return ReferenceBinding(reference, metadata, hashlib.sha256(metadata_bytes).hexdigest(),
                               image_sha256, version, canonical_path, metadata_path)
    except ReferenceUnavailable:
        raise
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise ReferenceUnavailable("Golden Reference files or metadata are unavailable or invalid.") from exc

def eligible_references(project: Project):
    references = GoldenReference.objects.filter(project=project, reference_group__isnull=True).select_related("project").order_by("device_class", "submitted_at")
    result = []
    for reference in references:
        try:
            binding = validate_reference(reference, project)
        except ReferenceUnavailable:
            continue
        result.append({"reference_id": str(reference.id), "device_class": reference.device_class, "binding": binding})
    return result

def get_reference_binding(project_id, reference_id) -> ReferenceBinding:
    project = Project.objects.filter(id=project_id, is_archived=False).first()
    if project is None:
        raise ReferenceUnavailable("Select an active project.")
    reference = GoldenReference.objects.filter(id=reference_id).select_related("project").first()
    if reference is None:
        raise ReferenceUnavailable("Select a submitted Golden Reference.")
    if reference.reference_group_id:
        raise ReferenceUnavailable("Vertical references are unavailable in the current Inspection workflow.")
    return validate_reference(reference, project)

def run_inspection(crop_bytes: bytes, filename: str):
    """Use the legacy perception service for a legacy reference."""
    return inspect_bytes(crop_bytes, filename, verify=True)

def run_hierarchical_inspection(crop_bytes: bytes, filename: str):
    return inspect_hierarchical_bytes(crop_bytes, filename)

def allocate_attempt(reference: GoldenReference, panel_id: str) -> int:
    """Reserve a monotonically increasing attempt number in a short SQLite transaction."""
    with transaction.atomic():
        # Begin with a write so SQLite acquires its writer lock before reading.
        InspectionSequence.objects.bulk_create(
            [InspectionSequence(golden_reference=reference, panel_id=panel_id, next_attempt=1)], ignore_conflicts=True)
        counter = InspectionSequence.objects.filter(golden_reference=reference, panel_id=panel_id)
        counter.update(next_attempt=F("next_attempt") + 1)
        return counter.values_list("next_attempt", flat=True).get() - 1

@measured("inspection_publish")
def publish_inspection(draft: InspectionDraft, *, confirmed: bool = False, expected_revision: int,
                       panel_batch=None, publication_files=None) -> Inspection:
    """Write immutable files into the reference's class folder and publish one database record."""
    if draft.panel_preparation:
        if (panel_batch is None or draft.batch_id != panel_batch.id or
                panel_batch.state != panel_batch.State.SUBMITTING):
            raise ValueError("Submit this device through its panel batch.")
    elif confirmed is not True:
        raise ValueError("Confirm that the reviewed observations represent the image.")
    if draft.revision != expected_revision:
        raise ValueError("This inspection draft changed. Reload before submitting.")
    if draft.state != InspectionDraft.State.READY or not draft.original_perception or not draft.perception:
        raise ValueError("Only a ready inspection draft can be submitted.")
    project = Project.objects.filter(id=draft.project_id, is_archived=False).first()
    if project is None:
        raise ValueError("Archived projects cannot receive inspections.")
    binding = get_reference_binding(draft.project_id, draft.golden_reference_id)
    if (binding.metadata_sha256 != draft.reference_metadata_sha256 or
            binding.image_sha256 != draft.reference_image_sha256 or binding.version != draft.reference_version):
        raise ValueError("The selected Golden Reference changed after inspection generation.")
    hierarchical = is_hierarchical(draft.perception)
    if (is_hierarchical(binding.metadata.get("perception")) != hierarchical or
            hierarchical != is_hierarchical(draft.original_perception)):
        raise ValueError("Inspection perception schema does not match the selected reference.")
    original = parse_perception(draft.original_perception)
    reviewed = parse_perception(draft.perception)
    if hierarchical:
        validate_reviewed(draft.original_perception, draft.perception, draft.corrections)
        if structural_errors(reviewed):
            raise ValueError("Inspection contains invalid device evidence. Reanalyse before submission.")
    if reviewed.status == ProcessingStatus.ERROR or original.status == ProcessingStatus.ERROR:
        raise ValueError("A failed perception result must be reanalysed before submission.")
    if (reviewed.inspection_id != original.inspection_id or reviewed.image is None or original.image is None or
            reviewed.image.sha256 != original.image.sha256 or reviewed.image.original_width != original.image.original_width or
            reviewed.image.original_height != original.image.original_height):
        raise ValueError("Original and reviewed perception do not describe the same canonical image.")
    try:
        source_path = draft_path(draft.source_image_path)
        crop_path = draft_path(draft.crop_image_path)
        source_bytes = source_path.read_bytes()
        crop_bytes = crop_path.read_bytes()
    except (OSError, ValueError) as exc:
        raise ValueError("Inspection source or canonical crop is missing.") from exc
    if hashlib.sha256(crop_bytes).hexdigest() != reviewed.image.sha256:
        raise ValueError("Canonical crop does not match the inspected image hash.")
    if draft.panel_preparation and (
            hashlib.sha256(source_bytes).hexdigest() != draft.source_sha256 or
            hashlib.sha256(crop_bytes).hexdigest() != draft.crop_sha256):
        raise ValueError("The stored panel image failed its integrity check.")
    annotation = _overlay_for_draft(draft, reviewed.model_dump(mode="json"))
    with transaction.atomic():
        claimed = InspectionDraft.objects.filter(id=draft.id, session_key=draft.session_key,
            state=InspectionDraft.State.READY, revision=expected_revision).update(state=InspectionDraft.State.SUBMITTING)
    if not claimed:
        raise ValueError("This draft changed or was already submitted.")
    stored = []
    try:
        attempt = allocate_attempt(draft.golden_reference, draft.panel_id)
        inspection_id = uuid.uuid4()
        class_folder = reference_path(project.name, str(project.folder_id), draft.golden_reference.device_class,
                                      str(draft.golden_reference_id))
        folder = class_folder / "Images"
        base = f"{attempt:04d}_{safe_folder_name(draft.panel_id, 'panel')}_{inspection_id}"
        source_ext = source_path.suffix.lower()
        if source_ext not in {".jpg", ".jpeg", ".png", ".webp"}:
            source_ext = ".bin"
        image_name, source_name = f"{base}.png", f"{base}_source{source_ext}"
        annotated_name, metadata_name = f"{base}_annotated.jpg", f"{base}.json"
        metadata = {
            "metadata_schema_version": "panelsight.inspection.v2" if hierarchical else "panelsight.inspection.v1", "inspection_id": str(inspection_id),
            "project": {"id": str(project.id), "name": project.name}, "panel_id": draft.panel_id,
            "device_class": {"name": draft.golden_reference.device_class},
            "golden_reference": {"id": str(draft.golden_reference_id), "version": binding.version,
                                 "metadata_sha256": binding.metadata_sha256, "image_sha256": binding.image_sha256},
            "associate_name": draft.associate_name, "attempt": attempt,
            "submitted_at": django_timezone.now().isoformat(), "processing_status": reviewed.status.value,
            "comparison_status": Inspection.ComparisonStatus.PENDING,
            "filenames": {"source": source_name, "image": image_name, "annotated": annotated_name, "metadata": metadata_name},
            "image_hashes": {"source_sha256": hashlib.sha256(source_bytes).hexdigest(),
                             "canonical_sha256": hashlib.sha256(crop_bytes).hexdigest(),
                             "annotated_sha256": hashlib.sha256(annotation).hexdigest()},
            "crop_box": draft.crop_box, "original_perception": draft.original_perception,
            "perception": reviewed.model_dump(mode="json"), "corrections": draft.corrections,
            "review_information": {"associate_confirmed": confirmed is True and panel_batch is None,
                                   "corrections_saved": bool(draft.corrections), "revision": draft.revision},
            "processing_warnings": [issue.model_dump(mode="json") for issue in reviewed.issues],
            "coordinate_conventions": reviewed.coordinates.model_dump(mode="json"),
            "provider": reviewed.provider.model_dump(mode="json"), "metrics": reviewed.metrics.model_dump(mode="json"),
        }
        if hierarchical:
            from .phase4 import inspection_evidence
            from spatial_engine.exceptions import SpatialError
            try:
                metadata["phase4"] = inspection_evidence(original if draft.verification else reviewed, crop_bytes,
                                                         binding.metadata, draft.verification)
            except SpatialError as exc:
                raise ValueError("The reference spatial evidence is invalid. Create a new reference version.") from exc
            metadata["golden_reference"]["slot_model_sha256"] = binding.metadata["phase4"]["slot_model"]["model_sha256"]
            from .phase5 import signature_sha
            if signature_sha(binding.metadata):
                metadata["golden_reference"]["wiring_signature_sha256"] = signature_sha(binding.metadata)
        if panel_batch is not None:
            metadata["panel_batch_id"] = str(panel_batch.id)
            metadata["inspector_name"] = draft.associate_name
        metadata = json.loads(redact(json.dumps(metadata, ensure_ascii=False), load_settings().secrets()))
        # Phase 2 already created this exact reference class folder; no parallel folder is created.
        if not folder.is_dir() or not (class_folder / "Metadata").is_dir():
            raise OSError("Golden Reference class folder is unavailable.")
        image_path = folder / image_name
        source_image_path = folder / source_name
        annotated_path = folder / annotated_name
        metadata_path = class_folder / "Metadata" / metadata_name
        write_bytes(source_image_path, source_bytes); stored.append(source_image_path)
        write_bytes(image_path, crop_bytes); stored.append(image_path)
        write_bytes(annotated_path, annotation); stored.append(annotated_path)
        write_bytes(metadata_path, (json.dumps(metadata, ensure_ascii=False, indent=2) + "\n").encode("utf-8")); stored.append(metadata_path)
        root = class_folder.resolve()
        rel = lambda path: path.resolve().relative_to(root).as_posix()
        with transaction.atomic():
            current = InspectionDraft.objects.select_for_update().get(id=draft.id, session_key=draft.session_key)
            if current.state != InspectionDraft.State.SUBMITTING or current.revision != expected_revision:
                raise ValueError("This draft changed or was already submitted.")
            if not Project.objects.filter(id=project.id, is_archived=False).exists():
                raise ValueError("The project was archived before submission.")
            record = Inspection.objects.create(
                id=inspection_id, source_draft=current, golden_reference=draft.golden_reference, submitted_by=current.created_by,
                panel_batch=panel_batch,
                panel_id=draft.panel_id, associate_name=draft.associate_name, attempt_number=attempt,
                device_name=(draft.golden_reference.registered_name if hierarchical else reviewed.device.name if reviewed.device else ""),
                device_id="" if hierarchical else reviewed.device_id.text if reviewed.device_id and reviewed.device_id.text else "",
                source_image_path=rel(source_image_path), image_path=rel(image_path),
                annotated_image_path=rel(annotated_path), metadata_path=rel(metadata_path),
                original_perception=draft.original_perception, perception=reviewed.model_dump(mode="json"),
                metadata=metadata, corrections=draft.corrections, crop_box=draft.crop_box,
                processing_status=reviewed.status.value, comparison_status=Inspection.ComparisonStatus.PENDING,
                reference_metadata_sha256=binding.metadata_sha256, reference_image_sha256=binding.image_sha256)
            current.state = InspectionDraft.State.SUBMITTED
            current.source_image_path = ""
            current.crop_image_path = ""
            current.save(update_fields=["state", "source_image_path", "crop_image_path", "updated_at"])
        if publication_files is not None:
            publication_files.extend(stored)
        # A panel may publish several devices inside one transaction.
        def remove_draft_files():
            try:
                draft_folder = source_path.parent.resolve()
                media_root = Path(settings.MEDIA_ROOT).resolve()
                if draft_folder.name == str(draft.id) and media_root in draft_folder.parents:
                    shutil.rmtree(draft_folder)
            except OSError:
                pass
        if panel_batch is None:
            remove_draft_files()
        else:
            transaction.on_commit(remove_draft_files)
        return record
    except Exception:
        for path in stored:
            path.unlink(missing_ok=True)
        InspectionDraft.objects.filter(id=draft.id, session_key=draft.session_key,
            state=InspectionDraft.State.SUBMITTING, revision=expected_revision).update(state=InspectionDraft.State.READY)
        raise

def _overlay_for_draft(draft: InspectionDraft, metadata: dict) -> bytes:
    from .perception import regenerate_overlay
    return regenerate_overlay(draft_path(draft.crop_image_path), metadata)
