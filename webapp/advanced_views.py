"""Administrator-only, non-publishing advanced inspection preview."""
import base64
import json
from pathlib import Path

from django.http import HttpResponseForbidden, HttpResponseNotAllowed, Http404
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect

from adaptive_verification.validation import run_validation
from adaptive_verification.inspection_summary import SummaryConfig, summary_markdown
from inspection_engine.config import load_settings
from inspection_engine.exceptions import ConfigError, PanelSightError
from inspection_engine.image_processing import load_image
from spatial_engine import SpatialError

from .access import advanced_preview_allowed
from .services.admission import AdmissionTimeout, admit
from .services.perception import crop_png


def _png_url(data):
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii") if data else None


@never_cache
@csrf_protect
def advanced_preview(request):
    from django.conf import settings as django_settings

    if not django_settings.PANELSIGHT_ADVANCED_PREVIEW:
        raise Http404
    if not advanced_preview_allowed(request):
        return HttpResponseForbidden("Administrator access is required.")
    if request.method not in ("GET", "POST"):
        return HttpResponseNotAllowed(["GET", "POST"])
    context = {"active_page": "advanced", "profile": "auto", "exclusions_json": ""}
    if request.method == "POST":
        profile = request.POST.get("profile", "auto")
        context["profile"] = profile
        context["exclusions_json"] = request.POST.get("exclusions", "")
        if profile not in ("auto", "terminal_block", "mcb", "fuse"):
            context["error"] = "Select a supported inspection profile."
        elif request.POST.get("authorize_live") != "yes":
            context["error"] = "Authorize sending this crop to ABBY before running validation."
        elif "image" not in request.FILES:
            context["error"] = "Select an image and confirm its crop."
        else:
            try:
                settings = load_settings()
                upload = request.FILES["image"]
                if upload.size > settings.max_file_bytes:
                    raise ValueError("Image exceeds the configured file size limit.")
                data = upload.read(settings.max_file_bytes + 1)
                if len(data) > settings.max_file_bytes:
                    raise ValueError("Image exceeds the configured file size limit.")
                loaded = load_image(data, settings=settings, name=Path(upload.name).name)
                crop_box = json.loads(request.POST.get("crop", ""))
                crop = crop_png(loaded, crop_box)
                config = SummaryConfig.model_validate_json(context["exclusions_json"] or "{}")
                if any(r.box_px[2] > crop_box["width"] or r.box_px[3] > crop_box["height"]
                       for r in config.ignore_regions):
                    raise ValueError("Exclusion exceeds crop")
                with admit(settings.max_concurrency):
                    run = run_validation(crop, profile=profile, name="preview-crop.png", settings=settings,
                                         summary_config=config)
                perception = run.inspection.primary.perception
                context.update({
                    "original_url": _png_url(crop), "annotated_url": _png_url(run.annotation_png),
                    "perception": perception, "summary": run.summary,
                    "devices": [*run.summary.devices, *run.summary.partial_devices] if run.summary else [],
                    "markdown": summary_markdown(run.summary) if run.summary else "",
                    "verification": run.inspection.verification, "findings": run.findings,
                    "structured_json": json.dumps(run.structured(), ensure_ascii=False, indent=2),
                })
            except ConfigError:
                context["error"] = "ABBY validation is not configured. Contact the system administrator."
            except (ValueError, TypeError, PanelSightError, SpatialError):
                context["error"] = "The image or crop could not be validated. Check the image and crop settings."
            except AdmissionTimeout:
                context["error"] = "Inspection capacity is busy. Retry shortly."
    return render(request, "webapp/advanced_preview.html", context)
