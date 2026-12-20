"""Project-scoped authorization for authenticated installations."""
from uuid import UUID

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.db.models import Q
from django.http import Http404, HttpResponseForbidden, JsonResponse
from django.urls import reverse

from .models import GenerationDraft, GoldenReference, Inspection, InspectionDraft, PanelInspectionBatch, Project, ProjectAccess

ROLES = {
    "admin": (ProjectAccess.Role.ADMINISTRATOR,),
    "inspect": (ProjectAccess.Role.ADMINISTRATOR, ProjectAccess.Role.ASSOCIATE),
    "review": (ProjectAccess.Role.ADMINISTRATOR, ProjectAccess.Role.REVIEWER),
    "read_reference": tuple(ProjectAccess.Role.values),
}


def projects_for(request, action, *, active=False):
    query = Project.objects.all()
    if active:
        query = query.filter(is_archived=False)
    if not settings.PANELSIGHT_REQUIRE_AUTH:
        return query
    user = request.user
    if not user.is_authenticated or not user.is_active:
        return query.none()
    if user.is_superuser:
        return query
    return query.filter(access_grants__user=user, access_grants__role__in=ROLES[action]).distinct()


def actor(request):
    return request.user if request.user.is_authenticated else None


def advanced_preview_allowed(request):
    user = request.user
    return bool(settings.PANELSIGHT_ADVANCED_PREVIEW and user.is_authenticated and user.is_active and
                (user.is_superuser or ProjectAccess.objects.filter(
                    user=user, role=ProjectAccess.Role.ADMINISTRATOR, project__is_archived=False).exists()))


# Every application route must be listed. New routes fail closed until assigned a policy.
POLICIES = {
    "advanced_preview": ("admin", None),
    "setup": ("admin", None), "project_create": ("create", None),
    "project_archive": ("admin", "project"), "generate": ("admin", "post"),
    "correct": ("admin", "generation"), "submit": ("admin", "generation"),
    "draft_image": ("admin", "generation"), "reference_detail": ("read_reference", "reference"),
    "reference_image": ("read_reference", "reference"), "inspect": ("inspect", None),
    "project_references": ("inspect", "project"), "inspection_generate": ("inspect", "post"),
    "inspection_correct": ("inspect", "inspection_draft"), "inspection_reanalyse": ("inspect", "inspection_draft"),
    "inspection_discard": ("inspect", "inspection_draft"), "inspection_submit": ("inspect", "inspection_draft"),
    "inspection_draft_image": ("inspect", "inspection_draft"), "inspection_results": ("review", None),
    "result_options": ("review", None),
    "inspection_review": ("review", "inspection"), "inspection_review_image": ("review", "inspection"),
    "inspection_retry": ("review", "inspection"), "history": ("review", "query"),
    "attest_absence": ("admin", "inspection"),
    "history_references": ("review", "project"), "history_directory": ("review", "project"),
    "history_attempt": ("review", "project"),
    "history_folder": ("review", "project"), "history_file": ("review", "project"),
    "panel_references": ("inspect", "project"), "panel_prepare": ("inspect", "post"),
    "panel_remove": ("inspect", "inspection_draft"), "panel_start": ("inspect", "project"),
    "panel_queue": ("inspect", None), "panel_retry": ("inspect", "inspection_draft"),
    "panel_device_output": ("inspect", "inspection_draft"), "panel_thumbnail": ("inspect", "inspection_draft"),
    "panel_submit": ("inspect", "batch"), "panel_resume": ("inspect", None),
    "setup_references": ("admin", "project"),
}


class AccessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        if not settings.PANELSIGHT_REQUIRE_AUTH:
            return None
        match = request.resolver_match
        if match and match.app_name == "admin":
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path(), reverse("login"))
            return None if request.user.is_active and request.user.is_superuser else HttpResponseForbidden()
        if not match or match.namespace != "webapp":
            return None
        if not request.user.is_authenticated or not request.user.is_active:
            if request.method != "GET" or match.url_name in {"project_references", "history_references"}:
                return JsonResponse({"ok": False, "error": "Authentication required."}, status=401)
            return redirect_to_login(request.get_full_path(), reverse("login"))
        policy = POLICIES.get(match.url_name)
        if not policy:
            return HttpResponseForbidden()
        action, target = policy
        if action == "create":
            return None if request.user.has_perm("webapp.add_project") else HttpResponseForbidden()
        if not target:
            return None
        project_id = None
        if target == "project":
            project_id = kwargs.get("project_id")
        elif target in ("post", "query"):
            value = request.POST.get("project_id") if target == "post" else request.GET.get("project")
            if not value and target == "query":
                return None
            try:
                project_id = UUID(str(value))
            except (ValueError, TypeError, AttributeError):
                raise Http404 from None
        elif target == "reference":
            project_id = GoldenReference.objects.filter(pk=kwargs["reference_id"]).values_list("project_id", flat=True).first()
        elif target == "inspection":
            project_id = Inspection.objects.filter(pk=kwargs["inspection_id"]).values_list("golden_reference__project_id", flat=True).first()
        elif target == "batch":
            project_id = PanelInspectionBatch.objects.filter(pk=kwargs["batch_id"], session_key=request.session.session_key,
                created_by=request.user).values_list("project_id", flat=True).first()
        else:
            key = request.session.session_key
            if target == "generation":
                query = GenerationDraft.objects.filter(session_key=key)
            else:
                query = InspectionDraft.objects.filter(Q(batch__isnull=True, session_key=key) | Q(batch__session_key=key))
            project_id = query.filter(pk=kwargs["draft_id"], created_by=request.user).values_list("project_id", flat=True).first()
        if not project_id or not projects_for(request, action).filter(pk=project_id).exists():
            if match.url_name in {"inspection_review", "inspection_review_image"} and project_id:
                own = Inspection.objects.filter(pk=kwargs["inspection_id"]).filter(
                    Q(panel_batch__created_by=request.user) | Q(panel_batch__isnull=True, submitted_by=request.user)).exists()
                if own and projects_for(request, "inspect").filter(pk=project_id).exists():
                    return None
            raise Http404
        return None
