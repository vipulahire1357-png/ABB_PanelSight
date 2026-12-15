from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from ..models import Project

def active_projects():
    return Project.objects.filter(is_archived=False)

def historical_projects():
    return Project.objects.all()

def create_project(name: str, description: str = "") -> Project:
    name = name.strip()
    if not name:
        raise ValueError("Project name is required.")
    if len(name) > 120:
        raise ValueError("Project name must be 120 characters or fewer.")
    if Project.objects.filter(name__iexact=name).exists():
        raise ValueError("A project with this name already exists.")
    try:
        with transaction.atomic():
            return Project.objects.create(name=name, description=description.strip())
    except IntegrityError:
        raise ValueError("A project with this name already exists.") from None

def archive_project(project: Project) -> Project:
    if not project.is_archived:
        project.is_archived = True
        project.archived_at = timezone.now()
        project.save(update_fields=["is_archived", "archived_at"])
    return project
