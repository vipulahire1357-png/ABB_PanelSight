"""Golden Reference draft extraction through the shared, reference-free engine."""
from __future__ import annotations

from django.core.files.base import ContentFile
from pathlib import Path

from panelsight.inspection.engine import InspectionEngine


def generate_job_observations(job):
    """Run the canonical extractor over the administrator-confirmed ROI.

    No expected reference, placeholder Golden Reference or comparison logic is used here.
    """
    engine = InspectionEngine()
    canonical_documents = []
    legacy_review_rows = []
    image_reports = []

    for index, image_record in enumerate(job.images.order_by("id")):
        roi = job.roi.get("bbox") if isinstance(job.roi, dict) else None
        if not roi:
            roi = _image_bounds(image_record.image.path)
        result = engine.extract(
            Path(image_record.image.path),
            roi,
            device_hint=job.device_type,
            context={
                "operator_id": f"user-{job.created_by_id or 0}",
                "project_id": f"project-{job.project_id}",
                "panel_id": f"project-{job.project_id}",
                "extraction_id": f"ref-{job.uid}-{index + 1}",
            },
        )
        document = result.observation
        canonical = document.model_dump(mode="json")
        canonical_documents.append(canonical)
        image_record.observation = canonical
        image_record.cropped_image.save(
            f"{job.uid}_{index + 1}_crop.png", ContentFile(result.cropped_image), save=False)
        image_record.annotated_image.save(
            f"{job.uid}_{index + 1}_annotated.png", ContentFile(result.annotated_image), save=False)
        image_record.save(update_fields=["observation", "cropped_image", "annotated_image"])

        for item in document.objects:
            legacy_review_rows.append({
                "id": item.candidate_id,
                "object_id": item.object_id,
                "image": image_record.original_name,
                "image_index": index,
                "kind": item.object_class,
                "bbox_xyxy_px": item.bbox_xyxy_px,
                "text": item.ocr_text or "",
                "terminal_id": item.terminal_label or "",
                "orientation": item.orientation,
                "status": item.status,
                "assignment_status": "UNVERIFIED",
                "evidence_class": "observed",
                "confidence": None,
                "uncertainty": item.uncertainty,
                "side": "upper",
            })
        for image in document.images:
            image_reports.append({
                "image_id": image.image_id,
                "file_name": image.file_name,
                "width_px": image.width_px,
                "height_px": image.height_px,
                "quality": image.quality,
            })

    provider = canonical_documents[0]["provider"] if canonical_documents else ""
    model = canonical_documents[0]["model"] if canonical_documents else ""
    simulated = any(document["simulated"] for document in canonical_documents)
    return {
        "schema_version": "panelsight.reference_draft.v1",
        "canonical_observations": canonical_documents,
        "observations": legacy_review_rows,
        "images": image_reports,
        "provider": provider,
        "model": model,
        "simulated": simulated,
        "engine_version": canonical_documents[0]["engine_version"] if canonical_documents else "",
        "warnings": [issue for document in canonical_documents for issue in document["issues"]],
        "review_note": "",
    }


def _image_bounds(path):
    from pathlib import Path
    from PIL import Image, ImageOps

    with Image.open(Path(path)) as image:
        image = ImageOps.exif_transpose(image)
        return [0, 0, image.width, image.height]
