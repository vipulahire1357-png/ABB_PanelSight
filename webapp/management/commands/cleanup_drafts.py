"""Remove abandoned, unsubmitted drafts after a retention period."""
from datetime import timedelta
import shutil
from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone
from webapp.models import GenerationDraft, InspectionDraft
from webapp.services.storage import draft_path

class Command(BaseCommand):
    help = "Delete unsubmitted PanelSight drafts older than the selected retention period (default 30 days)."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=30)

    def handle(self, *args, **options):
        days = options["days"]
        if days < 1:
            self.stderr.write("--days must be at least 1")
            return
        cutoff = timezone.now() - timedelta(days=days)
        drafts = GenerationDraft.objects.filter(updated_at__lt=cutoff, reference_group__isnull=True).exclude(state="submitted")
        removed = 0
        root = Path(settings.MEDIA_ROOT).resolve()
        for draft in drafts.iterator():
            candidates = [draft_path(path) for path in (draft.source_image_path, draft.crop_image_path) if path]
            directories = {path.parent for path in candidates}
            for folder in directories:
                if folder.name != str(draft.id) or root not in folder.parents:
                    raise ValueError("Refusing to clean a draft outside its UUID storage folder.")
                if folder.exists():
                    shutil.rmtree(folder)
            draft.delete()
            removed += 1
        inspections_removed = 0
        inspection_drafts = InspectionDraft.objects.filter(updated_at__lt=cutoff).filter(
            Q(panel_preparation=False) | Q(state=InspectionDraft.State.DISCARDED)).exclude(
            state__in=[InspectionDraft.State.SUBMITTED, InspectionDraft.State.SUBMITTING]
        ).exclude(inspection__isnull=False)
        for draft in inspection_drafts.iterator():
            candidates = [draft_path(path) for path in (draft.source_image_path, draft.crop_image_path) if path]
            directories = {path.parent for path in candidates}
            for folder in directories:
                if folder.name != str(draft.id) or root not in folder.parents:
                    raise ValueError("Refusing to clean an inspection draft outside its UUID storage folder.")
                if folder.exists():
                    shutil.rmtree(folder)
            draft.delete()
            inspections_removed += 1
        self.stdout.write(f"Removed {removed} generation draft(s) and {inspections_removed} inspection draft(s).")
