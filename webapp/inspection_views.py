"""Phase 3 associate workflow views; extraction and persistence remain in services."""
from __future__ import annotations
import json
import shutil
import uuid
from pathlib import Path
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from inspection_engine import load_settings
from inspection_engine.issue_policy import operator_perception_notes
from inspection_engine.redaction import redact
from inspection_engine.schemas import ProcessingStatus
from .forms import InspectionForm
from .access import actor, advanced_preview_allowed, projects_for
from .models import InspectionDraft
from .services.corrections import apply_inspection_label_edits, persist_inspection_corrections
from .services.phase5 import compare_and_verify_safely
from .services.comparison_policy import RECOMPARISON, record_policy_current
from .services.inspections import (ReferenceUnavailable, eligible_references, get_reference_binding,
                                   publish_inspection, run_hierarchical_inspection, run_inspection)
from .services.hierarchy import is_hierarchical
from .services.perception import (adaptive_configured, crop_png, decode_upload, regenerate_overlay,
                                  inspect_bound_hierarchical_bytes, verify_bound_hierarchical)
from .services.storage import draft_dir, draft_file, draft_path, write_bytes

def _error(message, status=400):
    return JsonResponse({"ok": False, "error": str(message)}, status=status)

def _draft(request, draft_id):
    if not request.session.session_key:
        raise Http404
    key = request.session.session_key
    scope = Q(batch__isnull=True, session_key=key) | Q(batch__session_key=key)
    return get_object_or_404(InspectionDraft.objects.filter(scope), id=draft_id, created_by=actor(request))

def _set_common_session(request, project_id, panel_id, associate_name):
    request.session["panelsight_inspection_project"] = str(project_id)
    request.session["panelsight_inspection_panel"] = panel_id
    request.session["panelsight_associate"] = associate_name

@require_GET
def inspect_page(request):
    if not request.session.session_key:
        request.session.create()
    projects = list(projects_for(request, "inspect", active=True))
    draft = InspectionDraft.objects.filter(session_key=request.session.session_key,
        project__in=projects, state__in=[InspectionDraft.State.UPLOADED, InspectionDraft.State.PROCESSING,
                   InspectionDraft.State.READY, InspectionDraft.State.ERROR,
                   InspectionDraft.State.SUBMITTING]).select_related("project", "golden_reference").first()
    selected = (str(draft.project_id) if draft else
                request.GET.get("project") or request.session.get("panelsight_inspection_project", ""))
    if selected and not any(str(project.id) == selected for project in projects):
        selected = str(projects[0].id) if projects else ""
    project = next((project for project in projects if str(project.id) == selected), None)
    references = eligible_references(project) if project else []
    context = {
        "active_page": "inspect", "projects": projects, "selected_project": selected,
        "advanced_preview_allowed": advanced_preview_allowed(request),
        "panel_id": draft.panel_id if draft else request.session.get("panelsight_inspection_panel", ""),
        "associate_name": draft.associate_name if draft else request.session.get("panelsight_associate", ""),
        "selected_reference": str(draft.golden_reference_id) if draft else "",
        "references": [{"reference_id": item["reference_id"], "device_class": item["binding"].reference.registered_name}
                       for item in references],
        "has_references": bool(references), "draft": draft, "generation_key": uuid.uuid4(),
        "success_message": request.session.pop("panelsight_inspection_success", ""),
    }
    if draft and draft.perception:
        context["operator_notes"] = operator_perception_notes(draft.perception)
        upper = draft.perception.get("upper", [])
        lower = draft.perception.get("lower", [])
        context["ferrule_rows"] = [
            {"upper": upper[index] if index < len(upper) else None,
             "lower": lower[index] if index < len(lower) else None}
            for index in range(max(len(upper), len(lower)))
        ]
    return render(request, "webapp/image_preparation_inspect.html", context)

@require_GET
def project_references(request, project_id):
    project = projects_for(request, "inspect", active=True).filter(id=project_id).first()
    if project is None:
        return _error("Select an active project.", 404)
    references = eligible_references(project)
    return JsonResponse({"ok": True, "references": [
        {"reference_id": item["reference_id"], "device_class": item["device_class"]} for item in references
    ], "message": "" if references else "No Golden References have been submitted for this project. Create a Golden Reference in Inspection Setup before inspecting devices."})

@require_POST
def generate_inspection(request):
    form = InspectionForm(request.POST, request.FILES)
    if not form.is_valid():
        return _error(" ".join(str(error) for errors in form.errors.values() for error in errors))
    if not request.session.session_key:
        request.session.create()
    project = projects_for(request, "inspect", active=True).filter(id=form.cleaned_data["project_id"]).first()
    if project is None:
        return _error("Select an active project.")
    try:
        binding = get_reference_binding(project.id, form.cleaned_data["golden_reference_id"])
    except ReferenceUnavailable as exc:
        return _error(exc)
    generation_key = form.cleaned_data["generation_key"]
    existing = InspectionDraft.objects.filter(generation_key=generation_key,
        session_key=request.session.session_key).first()
    if existing:
        if (existing.project_id != project.id or existing.panel_id != form.cleaned_data["panel_id"] or
                existing.golden_reference_id != binding.reference.id or existing.associate_name != form.cleaned_data["associate_name"]):
            return _error("This request key is already bound to different inspection details.", 409)
        return JsonResponse({"ok": True, "draft_id": str(existing.id), "state": existing.state, "reused": True})
    active = InspectionDraft.objects.filter(session_key=request.session.session_key,
        state__in=[InspectionDraft.State.UPLOADED, InspectionDraft.State.PROCESSING,
                   InspectionDraft.State.READY, InspectionDraft.State.ERROR,
                   InspectionDraft.State.SUBMITTING]).first()
    if active:
        return _error("Finish, reanalyse, or discard the current inspection before starting another.", 409)
    upload = form.cleaned_data.get("image")
    if upload is None:
        return _error("Upload or capture an image before inspecting.")
    try:
        source_bytes = upload.read()
        loaded = decode_upload(source_bytes, Path(upload.name).name)
        if loaded.source_format not in {"JPEG", "PNG", "WEBP"}:
            return _error("Only JPG, JPEG, PNG and WEBP images are supported.")
        crop_box = json.loads(form.cleaned_data["crop"])
        crop_bytes = crop_png(loaded, crop_box)
    except Exception as exc:
        return _error(exc)
    draft_id = uuid.uuid4()
    try:
        draft = InspectionDraft.objects.create(
            id=draft_id, generation_key=generation_key, session_key=request.session.session_key, created_by=actor(request),
            project=project, golden_reference=binding.reference,
            panel_id=form.cleaned_data["panel_id"], associate_name=form.cleaned_data["associate_name"],
            crop_box=crop_box, reference_metadata_sha256=binding.metadata_sha256,
            reference_image_sha256=binding.image_sha256, reference_version=binding.version,
            state=InspectionDraft.State.PROCESSING)
    except IntegrityError:
        existing = InspectionDraft.objects.filter(generation_key=generation_key,
            session_key=request.session.session_key).first()
        if existing:
            return JsonResponse({"ok": True, "draft_id": str(existing.id), "state": existing.state, "reused": True})
        return _error("Another inspection request is already processing.", 409)
    _set_common_session(request, project.id, draft.panel_id, draft.associate_name)
    folder = None
    try:
        folder = draft_dir(request.session.session_key, str(draft.id))
        extension = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}[loaded.source_format]
        source_path, crop_path = folder / f"source{extension}", folder / "crop.png"
        write_bytes(source_path, source_bytes)
        write_bytes(crop_path, crop_bytes)
        draft.source_image_path = source_path.relative_to(settings.MEDIA_ROOT).as_posix()
        draft.crop_image_path = crop_path.relative_to(settings.MEDIA_ROOT).as_posix()
        draft.save(update_fields=["source_image_path", "crop_image_path", "updated_at"])
        inspect = run_hierarchical_inspection if is_hierarchical(binding.metadata.get("perception")) else run_inspection
        verification = None
        if adaptive_configured() and is_hierarchical(binding.metadata.get("perception")):
            metadata, annotated, verification = inspect_bound_hierarchical_bytes(crop_bytes, f"inspection{extension}", binding.metadata)
        else:
            metadata, annotated = inspect(crop_bytes, f"inspection{extension}")
            if is_hierarchical(binding.metadata.get("perception")):
                verification = verify_bound_hierarchical(crop_bytes, metadata, binding.metadata)
        metadata = json.loads(redact(json.dumps(metadata, ensure_ascii=False), load_settings().secrets()))
        if metadata.get("device"):
            metadata["device"]["name"] = binding.reference.registered_name
        draft.original_perception = metadata
        draft.verification = verification
        draft.perception = json.loads(json.dumps(metadata))
        draft.state = (InspectionDraft.State.ERROR if metadata.get("status") == ProcessingStatus.ERROR.value
                       else InspectionDraft.State.READY)
        draft.last_error = metadata.get("error", {}).get("message", "") if draft.state == InspectionDraft.State.ERROR else ""
        if annotated:
            write_bytes(folder / "annotated.jpg", annotated)
        draft.save(update_fields=["original_perception", "perception", "verification", "state", "last_error", "updated_at"])
        return JsonResponse({"ok": True, "draft_id": str(draft.id), "state": draft.state})
    except Exception:
        if folder and folder.exists():
            shutil.rmtree(folder)
        draft.source_image_path = ""
        draft.crop_image_path = ""
        draft.state = InspectionDraft.State.ERROR
        draft.last_error = "Inspection generation failed while processing or storing the canonical crop."
        draft.save(update_fields=["source_image_path", "crop_image_path", "state", "last_error", "updated_at"])
        return JsonResponse({"ok": True, "draft_id": str(draft.id), "state": draft.state,
                             "warning": draft.last_error})

@require_POST
def correct_inspection(request, draft_id):
    draft = _draft(request, draft_id)
    if draft.state != InspectionDraft.State.READY:
        return _error("Only a ready inspection can be edited.", 409)
    try:
        payload = json.loads(request.body or b"{}")
        if not isinstance(payload, dict) or set(payload) != {"revision", "edits"}:
            return _error("Correction request must contain only revision and label edits.")
        revision = int(payload["revision"])
        edits = payload["edits"]
        if revision != draft.revision:
            return _error("This inspection changed. Reload it before editing.", 409)
        metadata, corrections, overlay = apply_inspection_label_edits(draft, edits, revision, draft.associate_name)
        annotation_path = draft_path(draft.crop_image_path).parent / f"annotated-r{revision + 1}.jpg"
        written = False
        try:
            with transaction.atomic():
                claimed = InspectionDraft.objects.filter(id=draft.id,
                    **({"batch__session_key": request.session.session_key} if draft.batch_id else
                       {"session_key": request.session.session_key, "batch__isnull": True}),
                    state=InspectionDraft.State.READY, revision=revision).update(revision=revision + 1)
                if not claimed:
                    return _error("This inspection changed. Reload it before editing.", 409)
                persist_inspection_corrections(draft, revision, metadata, corrections, overlay)
                written = True
        except Exception:
            if written:
                annotation_path.unlink(missing_ok=True)
            raise
        return JsonResponse({"ok": True, "revision": draft.revision, "perception": draft.perception})
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        return _error(exc)
    except OSError:
        return _error("Could not save the updated annotation. The inspection draft is unchanged.", 500)

@require_POST
def reanalyse_inspection(request, draft_id):
    draft = _draft(request, draft_id)
    if draft.panel_preparation:
        return _error("Retry failed panel devices from the panel record.", 409)
    if draft.state not in {InspectionDraft.State.READY, InspectionDraft.State.ERROR}:
        return _error("This inspection cannot be reanalysed in its current state.", 409)
    try:
        payload = json.loads(request.body or b"{}")
        if not isinstance(payload, dict) or set(payload) != {"revision"}:
            return _error("Reanalysis request must contain the current revision.")
        revision = int(payload["revision"])
        if revision != draft.revision:
            return _error("This inspection changed. Reload it before reanalysis.", 409)
        with transaction.atomic():
            claimed = InspectionDraft.objects.filter(id=draft.id, session_key=request.session.session_key,
                state__in=[InspectionDraft.State.READY, InspectionDraft.State.ERROR], revision=revision).update(
                    state=InspectionDraft.State.PROCESSING, revision=F("revision") + 1)
            if not claimed:
                return _error("This inspection is already being processed.", 409)
            old_run = {"revision": revision, "original_perception": draft.original_perception, "verification": draft.verification,
                       "perception": draft.perception, "corrections": draft.corrections,
                       "recorded_at": timezone.now().isoformat()}
            draft.processing_history = [*draft.processing_history, old_run]
            draft.state = InspectionDraft.State.PROCESSING
            draft.revision = revision + 1
            draft.save(update_fields=["state", "revision", "processing_history", "updated_at"])
        crop_bytes = draft_path(draft.crop_image_path).read_bytes()
        binding = get_reference_binding(draft.project_id, draft.golden_reference_id)
        if binding.metadata_sha256 != draft.reference_metadata_sha256 or binding.image_sha256 != draft.reference_image_sha256:
            raise ValueError("The selected Golden Reference changed.")
        inspect = run_hierarchical_inspection if is_hierarchical(binding.metadata.get("perception")) else run_inspection
        verification = None
        if adaptive_configured() and is_hierarchical(binding.metadata.get("perception")):
            metadata, annotated, verification = inspect_bound_hierarchical_bytes(crop_bytes, "inspection.png", binding.metadata)
        else:
            metadata, annotated = inspect(crop_bytes, "inspection.png")
            if is_hierarchical(binding.metadata.get("perception")):
                verification = verify_bound_hierarchical(crop_bytes, metadata, binding.metadata)
        metadata = json.loads(redact(json.dumps(metadata, ensure_ascii=False), load_settings().secrets()))
        if metadata.get("device"):
            metadata["device"]["name"] = draft.golden_reference.registered_name
        folder = draft_path(draft.crop_image_path).parent
        if annotated:
            write_bytes(folder / f"annotated-r{draft.revision}.jpg", annotated)
        draft.original_perception = metadata
        draft.verification = verification
        draft.perception = json.loads(json.dumps(metadata))
        draft.corrections = []
        draft.last_error = metadata.get("error", {}).get("message", "") if metadata.get("status") == ProcessingStatus.ERROR.value else ""
        draft.state = InspectionDraft.State.ERROR if metadata.get("status") == ProcessingStatus.ERROR.value else InspectionDraft.State.READY
        draft.save(update_fields=["original_perception", "perception", "verification", "corrections", "last_error", "state", "updated_at"])
        return JsonResponse({"ok": True, "draft_id": str(draft.id), "state": draft.state, "revision": draft.revision})
    except Exception:
        draft.refresh_from_db()
        draft.state = InspectionDraft.State.ERROR
        draft.last_error = "Reanalysis failed. Retry explicitly or discard this draft."
        draft.save(update_fields=["state", "last_error", "updated_at"])
        return _error(draft.last_error, 502)

@require_POST
def discard_inspection(request, draft_id):
    draft = _draft(request, draft_id)
    if draft.panel_preparation:
        return _error("Manage panel images in the panel preparation card.", 409)
    if draft.state in {InspectionDraft.State.PROCESSING, InspectionDraft.State.SUBMITTING, InspectionDraft.State.SUBMITTED}:
        return _error("A submitted or submitting inspection cannot be discarded.", 409)
    _set_common_session(request, draft.project_id, draft.panel_id, draft.associate_name)
    changed = InspectionDraft.objects.filter(id=draft.id, session_key=request.session.session_key,
        state=draft.state, revision=draft.revision).update(state=InspectionDraft.State.DISCARDED, revision=F("revision") + 1)
    if not changed:
        return _error("This inspection changed. Reload the page.", 409)
    if draft.crop_image_path:
        folder = draft_path(draft.crop_image_path).parent.resolve()
        media_root = Path(settings.MEDIA_ROOT).resolve()
        if folder.name == str(draft.id) and media_root in folder.parents:
            try:
                shutil.rmtree(folder)
            except OSError:
                pass  # The retention cleanup command can remove a locked discarded folder later.
    return JsonResponse({"ok": True})

@require_POST
def submit_inspection(request, draft_id):
    draft = _draft(request, draft_id)
    if draft.panel_preparation:
        return _error("Submit this device through its panel.", 409)
    try:
        payload = json.loads(request.body or b"{}")
        if not isinstance(payload, dict) or "revision" not in payload or set(payload) - {"revision", "confirmed"}:
            return _error("Submission request must contain a revision.")
        if payload.get("confirmed", True) is not True:
            return _error("Inspection submission was declined.", 422)
        revision = int(payload["revision"])
        if draft.state == InspectionDraft.State.SUBMITTED and revision == draft.revision:
            record = draft.inspection
        else:
            record = publish_inspection(draft, confirmed=True, expected_revision=revision)
    except ValueError as exc:
        return _error(exc, 422 if "Confirm" in str(exc) or "failed" in str(exc) else 409)
    except (TypeError, KeyError, json.JSONDecodeError):
        return _error("Invalid inspection submission request.")
    _set_common_session(request, draft.project_id, draft.panel_id, draft.associate_name)
    status = record.comparison_status
    if status == record.ComparisonStatus.PENDING:
        status = compare_and_verify_safely(record.id)
    elif record.current_comparison_id and not record_policy_current(record.current_comparison):
        status = RECOMPARISON
    request.session["panelsight_inspection_success"] = (
        f"Inspection saved for Panel {record.panel_id}, {record.device_class}. Inspection ID: {record.id}. "
        f"Comparison status: {status}.")
    return JsonResponse({"ok": True, "inspection_id": str(record.id), "panel_id": record.panel_id,
                         "device_class": record.device_class, "comparison_status": status})

@require_GET
def inspection_draft_image(request, draft_id, kind):
    draft = _draft(request, draft_id)
    if kind == "annotated" and draft.panel_preparation:
        if not draft.perception or not draft.crop_image_path:
            raise Http404
        try:
            from .services.panels import _image_bytes
            _image_bytes(draft)
            image = regenerate_overlay(draft_file(draft, draft.crop_image_path), draft.perception)
        except (ValueError, OSError):
            raise Http404 from None
        response = HttpResponse(image, content_type="image/jpeg")
        response["Cache-Control"] = "private, no-store"
        return response
    paths = {"source": draft.source_image_path, "crop": draft.crop_image_path}
    if kind == "annotated":
        parent = Path(draft.crop_image_path).parent.as_posix()
        revision_path = f"{parent}/annotated-r{draft.revision}.jpg" if draft.revision > 1 else f"{parent}/annotated.jpg"
        paths[kind] = revision_path
    if kind not in paths or not paths[kind]:
        raise Http404
    try:
        path = draft_file(draft, paths[kind])
    except (ValueError, OSError, RuntimeError):
        raise Http404 from None
    if not path.is_file():
        raise Http404
    response = FileResponse(path.open("rb"), content_type="image/jpeg" if path.suffix.lower() in {".jpg", ".jpeg"} else "image/png")
    response["Cache-Control"] = "private, no-store"
    return response
