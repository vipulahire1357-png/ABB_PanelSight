"""Application-wide role policies and ownership checks."""
from uuid import UUID

from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.views import redirect_to_login
from django.db.models import F, Q
from django.http import Http404, HttpResponseForbidden, JsonResponse
from django.urls import reverse

from .models import GenerationDraft, GoldenReference, Inspection, InspectionDraft, PanelInspectionBatch, Project, ReferenceGroup

ADMIN = "ADMIN"
INSPECTOR = "INSPECTOR"
ROLES = (ADMIN, INSPECTOR)
ACTIONS = {
    "admin": (ADMIN,),
    "review": (ADMIN,),
    "inspect": ROLES,
    "results": ROLES,
    "read_reference": ROLES,
}


def role_for(user):
    if not user.is_authenticated or not user.is_active:
        return None
    names = list(user.groups.values_list("name", flat=True)[:2])
    return names[0] if len(names) == 1 and names[0] in ROLES else None


def role_context(request):
    return {"panel_role": getattr(request, "panel_role", None)}


def projects_for(request, action, *, active=False):
    query = Project.objects.all()
    if active:
        query = query.filter(is_archived=False)
    if role_for(request.user) not in ACTIONS.get(action, ()):
        return query.none()
    return query


def actor(request):
    return request.user if request.user.is_authenticated else None


def advanced_preview_allowed(request):
    return bool(settings.PANELSIGHT_ADVANCED_PREVIEW and role_for(request.user) == ADMIN)


# New application routes are denied until a policy is assigned.
POLICIES = {
    "advanced_preview": ("admin", None),
    "setup": ("admin", None), "project_create": ("admin", None),
    "project_archive": ("admin", "project"), "generate": ("admin", "post"),
    "correct": ("admin", "generation"), "submit": ("admin", "generation"),
    "draft_image": ("admin", "generation"), "reference_detail": ("read_reference", "reference"),
    "reference_image": ("read_reference", "reference"), "inspect": ("inspect", None),
    "project_references": ("inspect", "project"), "inspection_generate": ("inspect", "post"),
    "inspection_correct": ("inspect", "inspection_draft"), "inspection_reanalyse": ("inspect", "inspection_draft"),
    "inspection_discard": ("inspect", "inspection_draft"), "inspection_submit": ("inspect", "inspection_draft"),
    "inspection_draft_image": ("inspect", "inspection_draft"), "inspection_results": ("results", None),
    "result_options": ("results", "project"), "inspection_review": ("results", "inspection"),
    "inspection_review_image": ("results", "inspection"), "inspection_retry": ("review", "inspection"),
    "history": ("admin", "query"), "attest_absence": ("admin", "inspection"),
    "history_references": ("admin", "project"), "history_directory": ("admin", "project"),
    "history_attempt": ("admin", "project"), "history_folder": ("admin", "project"),
    "history_file": ("admin", "project"), "panel_references": ("inspect", "project"),
    "panel_prepare": ("inspect", "post"), "panel_remove": ("inspect", "inspection_draft"),
    "panel_start": ("inspect", "project"), "panel_queue": ("inspect", None),
    "panel_retry": ("inspect", "inspection_draft"), "panel_device_output": ("inspect", "inspection_draft"),
    "panel_thumbnail": ("inspect", "inspection_draft"), "panel_submit": ("inspect", "batch"),
    "panel_resume": ("inspect", None), "setup_references": ("admin", "project"),
    "group_create": ("admin", None), "group_resume": ("admin", "group_resume"),
    "group_status": ("admin", "group_read"), "group_detail": ("admin", "group_read"),
    "group_prepare": ("admin", "group_owner"), "group_remove": ("admin", "group_owner"),
    "group_generate": ("admin", "group_owner"), "group_retry": ("admin", "group_draft"),
    "group_device_detail": ("admin", "group_draft_read"), "group_correct": ("admin", "group_draft"),
    "group_publish": ("admin", "group_draft"), "group_image": ("admin", "group_draft_read"),
}

RESOURCE_ROUTES = {
    "setup_references", "project_references", "panel_references", "result_options", "history_references",
    "draft_image", "reference_image", "inspection_draft_image", "inspection_review_image", "history_file",
    "panel_queue", "panel_device_output", "panel_thumbnail", "panel_resume",
    "group_status", "group_detail", "group_device_detail", "group_image",
}


class AccessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        match = request.resolver_match
        if not match or match.namespace != "webapp":
            return None
        user = request.user
        if not user.is_authenticated or not user.is_active:
            if request.method != "GET" or match.url_name in RESOURCE_ROUTES or request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return JsonResponse({"ok": False, "error": "Authentication required."}, status=403)
            return redirect_to_login(request.get_full_path(), reverse("login"))
        role = role_for(user)
        request.panel_role = role
        policy = POLICIES.get(match.url_name)
        if not role or not policy or role not in ACTIONS[policy[0]]:
            return HttpResponseForbidden("Access denied.")
        if role == INSPECTOR and match.url_name in {"inspection_review", "inspection_review_image"} and (
                request.GET.get("history") == "1" or request.GET.get("device_history") == "1"):
            return HttpResponseForbidden("History access is restricted to administrators.")
        action, target = policy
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
            refs = GoldenReference.objects.filter(pk=kwargs["reference_id"])
            if role == INSPECTOR:
                refs = refs.filter(reference_group__isnull=True)
            project_id = refs.values_list("project_id", flat=True).first()
        elif target == "inspection":
            inspection = Inspection.objects.filter(pk=kwargs["inspection_id"])
            if role == INSPECTOR:
                inspection = inspection.filter(Q(panel_batch__created_by=user) | Q(panel_batch__isnull=True, submitted_by=user))
            project_id = inspection.values_list("golden_reference__project_id", flat=True).first()
        elif target == "batch":
            project_id = PanelInspectionBatch.objects.filter(pk=kwargs["batch_id"], session_key=request.session.session_key,
                created_by=user).values_list("project_id", flat=True).first()
        elif target in {"group_resume", "group_read", "group_owner"}:
            groups = ReferenceGroup.objects.filter(pk=kwargs["group_id"])
            if target == "group_resume":
                groups = groups.filter(created_by=user)
            elif target == "group_read":
                groups = groups.filter(Q(created_by=user, session_key=request.session.session_key) | Q(state="completed"))
            else:
                groups = groups.filter(created_by=user, session_key=request.session.session_key)
            project_id = groups.values_list("project_id", flat=True).first()
        elif target in {"group_draft", "group_draft_read"}:
            drafts = GenerationDraft.objects.filter(pk=kwargs["draft_id"], reference_group__isnull=False,
                project_id=F("reference_group__project_id"))
            owned = Q(reference_group__created_by=user, reference_group__session_key=request.session.session_key)
            if target == "group_draft_read":
                owned |= Q(state="submitted", published_reference__isnull=False)
            project_id = drafts.filter(owned).values_list("project_id", flat=True).first()
        else:
            key = request.session.session_key
            if target == "generation":
                query = GenerationDraft.objects.filter(session_key=key, reference_group__isnull=True)
            else:
                query = InspectionDraft.objects.filter(Q(batch__isnull=True, session_key=key) | Q(batch__session_key=key))
            project_id = query.filter(pk=kwargs["draft_id"], created_by=user).values_list("project_id", flat=True).first()
        if not project_id or not projects_for(request, action).filter(pk=project_id).exists():
            raise Http404
        return None
