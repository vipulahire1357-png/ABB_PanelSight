from tests.auth_helpers import admin_client
import hashlib
import json
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.test.utils import override_settings
from django.urls import reverse
from PIL import Image
import pytest

from inspection_engine.schemas import PerceptionResult
from webapp.models import GoldenReference, Inspection, InspectionDraft, Project
from webapp.services.storage import reference_path
from tests.test_webapp import sample_perception


def perception_for(image_bytes, status="NEEDS_REVIEW"):
    data = sample_perception()
    data["status"] = status
    data["image"] = {"name": "inspection.png", "sha256": hashlib.sha256(image_bytes).hexdigest(),
                     "source_format": "PNG", "original_width": 400, "original_height": 300,
                     "sent_width": 400, "sent_height": 300, "scale_x": 1.0, "scale_y": 1.0,
                     "transforms": []}
    return PerceptionResult.model_validate(data).model_dump(mode="json")


def make_reference(project, reference_root, crop_bytes=None):
    crop_bytes = crop_bytes or Image.new("RGB", (80, 80), "white").tobytes()
    if not crop_bytes.startswith(b"\x89PNG"):
        import io
        stream = io.BytesIO()
        Image.new("RGB", (80, 80), "white").save(stream, format="PNG")
        crop_bytes = stream.getvalue()
    ref_id = uuid4()
    folder = reference_path(project.name, str(project.folder_id), "Breaker", str(ref_id))
    (folder / "Images").mkdir(parents=True)
    (folder / "Metadata").mkdir()
    crop_path = folder / "Images" / "reference.png"
    source_path = folder / "Images" / "source.png"
    annotation_path = folder / "Images" / "annotation.jpg"
    metadata_path = folder / "Metadata" / "reference.json"
    crop_path.write_bytes(crop_bytes)
    source_path.write_bytes(crop_bytes)
    annotation_path.write_bytes(b"annotation")
    perception = perception_for(crop_bytes)
    metadata = {"metadata_schema_version": "panelsight.golden_reference.v1", "golden_reference_id": str(ref_id),
                "version": 1, "project": {"id": str(project.id), "name": project.name},
                "device_class": {"id": str(ref_id), "name": "Breaker"},
                "image_hashes": {"source_sha256": hashlib.sha256(crop_bytes).hexdigest(),
                                 "canonical_sha256": hashlib.sha256(crop_bytes).hexdigest(),
                                 "annotated_sha256": hashlib.sha256(b"annotation").hexdigest()},
                "perception": perception, "original_perception": perception}
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    return GoldenReference.objects.create(id=ref_id, project=project, device_class="Breaker", device_name="MCCB",
        admin_name="Admin", image_path=source_path.relative_to(reference_root).as_posix(),
        cropped_image_path=crop_path.relative_to(reference_root).as_posix(),
        annotated_image_path=annotation_path.relative_to(reference_root).as_posix(),
        metadata_path=metadata_path.relative_to(reference_root).as_posix(), metadata=metadata,
        original_metadata=perception)


@pytest.mark.django_db
def test_reference_list_exposes_only_id_and_class_and_requires_active_project(tmp_path):
    project = Project.objects.create(name="Inspect API")
    with override_settings(REFERENCE_ROOT=tmp_path):
        ref = make_reference(project, tmp_path)
        client = admin_client()
        response = client.get(reverse("webapp:project_references", args=[project.id]))
        assert response.status_code == 200
        assert response.json()["references"] == [{"reference_id": str(ref.id), "device_class": "Breaker"}]
        assert "MCCB" not in response.content.decode()
        project.is_archived = True
        project.save(update_fields=["is_archived"])
        assert client.get(reverse("webapp:project_references", args=[project.id])).status_code == 404


@pytest.mark.django_db
def test_inspection_generation_uses_cropped_image_and_is_session_scoped(tmp_path):
    project = Project.objects.create(name="Generation")
    fixture = Path(__file__).parent / "fixtures" / "synthetic_device.png"
    client = admin_client()
    client.get(reverse("webapp:inspect"))
    session_key = client.session.session_key
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references"):
        ref = make_reference(project, tmp_path / "references")
        data = {"project_id": str(project.id), "panel_id": "0007-A", "golden_reference_id": str(ref.id),
                "associate_name": "Operator", "crop": '{"x":10,"y":10,"width":400,"height":300}',
                "generation_key": str(uuid4()), "image": SimpleUploadedFile("panel.png", fixture.read_bytes(), content_type="image/png")}
        with patch("webapp.inspection_views.run_inspection", side_effect=lambda content, name: (perception_for(content), b"overlay")) as engine:
            response = client.post(reverse("webapp:inspection_generate"), data)
        assert response.status_code == 200
        engine.assert_called_once()
        draft = InspectionDraft.objects.get(session_key=session_key)
        assert draft.panel_id == "0007-A"
        assert draft.state == InspectionDraft.State.READY
        assert (tmp_path / "drafts" / draft.crop_image_path).is_file()
        assert (tmp_path / "drafts" / draft.source_image_path).is_file()
        other = admin_client()
        assert other.get(reverse("webapp:inspection_draft_image", args=[draft.id, "crop"])).status_code == 404
        draft_folder = (tmp_path / "drafts" / draft.crop_image_path).parent
        discarded = client.post(reverse("webapp:inspection_discard", args=[draft.id]), data="{}", content_type="application/json")
        assert discarded.status_code == 200
        assert not draft_folder.exists()


@pytest.mark.django_db
def test_needs_review_can_submit_and_attempt_is_persisted_with_reference_binding(tmp_path):
    project = Project.objects.create(name="Submission")
    source = Image.new("RGB", (400, 300), "white")
    import io
    out = io.BytesIO(); source.save(out, format="PNG"); crop_bytes = out.getvalue()
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references"):
        ref = make_reference(project, tmp_path / "references")
        session = admin_client(); session.get(reverse("webapp:inspect")); session_key = session.session.session_key
        folder = tmp_path / "drafts" / "sessionhash" / str(uuid4()); folder.mkdir(parents=True)
        crop_path, source_path = folder / "crop.png", folder / "source.png"
        crop_path.write_bytes(crop_bytes); source_path.write_bytes(crop_bytes)
        relative_crop = crop_path.relative_to(tmp_path / "drafts").as_posix()
        relative_source = source_path.relative_to(tmp_path / "drafts").as_posix()
        metadata = perception_for(crop_bytes)
        from webapp.services.inspections import get_reference_binding
        binding = get_reference_binding(project.id, ref.id)
        draft = InspectionDraft.objects.create(created_by=session._panelsight_user, session_key=session_key, project=project, golden_reference=ref,
            panel_id="0007-A", associate_name="Operator", source_image_path=relative_source,
            crop_image_path=relative_crop, crop_box={"x": 0, "y": 0, "width": 400, "height": 300},
            original_perception=metadata, perception=metadata, state=InspectionDraft.State.READY,
            reference_metadata_sha256=binding.metadata_sha256, reference_image_sha256=binding.image_sha256,
            reference_version=binding.version)
        response = session.post(reverse("webapp:inspection_submit", args=[draft.id]),
                                data=json.dumps({"revision": 1, "confirmed": True}), content_type="application/json")
        assert response.status_code == 200
        record = Inspection.objects.get(source_draft=draft)
        assert record.attempt_number == 1
        assert record.panel_id == "0007-A"
        assert response.json()["comparison_status"] == record.comparison_status
        assert record.comparison_status in {"PASS", "FAIL", "INCOMPLETE", "ERROR"}
        assert record.reference_metadata_sha256 == binding.metadata_sha256
        class_folder = reference_path(project.name, str(project.folder_id), ref.device_class, str(ref.id))
        assert (class_folder / Path(record.image_path)).is_file()
        assert InspectionDraft.objects.get(id=draft.id).state == InspectionDraft.State.SUBMITTED


@pytest.mark.django_db
def test_correction_allowlist_preserves_original_ai_text_and_audits_label_edit(tmp_path):
    project = Project.objects.create(name="Correction")
    with override_settings(REFERENCE_ROOT=tmp_path / "references", MEDIA_ROOT=tmp_path / "drafts"):
        ref = make_reference(project, tmp_path / "references")
        from webapp.services.inspections import get_reference_binding
        binding = get_reference_binding(project.id, ref.id)
        draft = InspectionDraft.objects.create(session_key="correction-session", project=project,
            golden_reference=ref, panel_id="P-1", associate_name="Reviewer", crop_image_path="crop.png",
            original_perception=sample_perception(), perception=sample_perception(), state=InspectionDraft.State.READY,
            reference_metadata_sha256=binding.metadata_sha256, reference_image_sha256=binding.image_sha256,
            reference_version=binding.version)
        from webapp.services.corrections import apply_inspection_label_edits
        with patch("webapp.services.corrections.regenerate_overlay", return_value=b"overlay"):
            reviewed, audit, _ = apply_inspection_label_edits(draft, {"U01": "-X2"}, 1, "Reviewer")
            assert reviewed["upper"][0]["text"] == "-X2"
            assert draft.original_perception["upper"][0]["text"] == "-X1"
            assert audit[0]["original_ai_value"] == "-X1"
            assert audit[0]["previous_reviewed_value"] == "-X1"
            assert audit[0]["new_reviewed_value"] == "-X2"
            assert audit[0]["associate_name"] == "Reviewer"
            with pytest.raises(ValueError):
                apply_inspection_label_edits(draft, {"U01": {"box_px": [1, 2, 3, 4]}}, 1, "Reviewer")


@pytest.mark.django_db
def test_total_error_is_blocked_from_submission(tmp_path):
    project = Project.objects.create(name="Error result")
    client = admin_client(); client.get(reverse("webapp:inspect")); session_key = client.session.session_key
    with override_settings(REFERENCE_ROOT=tmp_path / "references"):
        ref = make_reference(project, tmp_path / "references")
        from webapp.services.inspections import get_reference_binding
        binding = get_reference_binding(project.id, ref.id)
        error_result = perception_for(b"unrelated", status="ERROR")
        draft = InspectionDraft.objects.create(created_by=client._panelsight_user, session_key=session_key, project=project, golden_reference=ref,
            panel_id="P-ERR", associate_name="Reviewer", original_perception=error_result,
            perception=error_result, state=InspectionDraft.State.ERROR,
            reference_metadata_sha256=binding.metadata_sha256, reference_image_sha256=binding.image_sha256,
            reference_version=binding.version)
        response = client.post(reverse("webapp:inspection_submit", args=[draft.id]),
            data=json.dumps({"revision": 1, "confirmed": True}), content_type="application/json")
        assert response.status_code == 409
        assert Inspection.objects.count() == 0
