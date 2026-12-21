"""Compare or retry inspections with the Phase 4 engine (offline; never calls ABBY).

Examples (PowerShell):
    python manage.py compare_inspections --pending
    python manage.py compare_inspections --pending --include-errors
    python manage.py compare_inspections --inspection 3f2a...-uuid
    python manage.py compare_inspections --inspection 3f2a...-uuid --new-revision
"""
import uuid
from django.core.management.base import BaseCommand, CommandError

from webapp.models import Inspection
from webapp.services.comparison import ComparisonPersistenceError, compare_inspection, pending_inspections


class Command(BaseCommand):
    help = "Run the deterministic Phase 4 comparison for pending or specific inspections."

    def add_arguments(self, parser):
        target = parser.add_mutually_exclusive_group(required=True)
        target.add_argument("--pending", action="store_true", help="Compare inspections in PENDING_COMPARISON")
        target.add_argument("--inspection", action="append", type=uuid.UUID, help="Inspection UUID (repeatable)")
        parser.add_argument("--include-errors", action="store_true", help="With --pending, also retry ERROR results")
        parser.add_argument("--new-revision", action="store_true", help="Record an explicitly authorized re-comparison")
        parser.add_argument("--limit", type=int, default=0)

    def handle(self, *args, **options):
        if options["limit"] < 0:
            raise CommandError("--limit must be zero or greater.")
        if options["include_errors"] and not options["pending"]:
            raise CommandError("--include-errors requires --pending.")
        if options["pending"]:
            pending = pending_inspections(options["include_errors"]).values_list("id", flat=True)
            ids = list(pending[:options["limit"]] if options["limit"] else pending)
        else:
            ids = options["inspection"]
            missing = [i for i in ids if not Inspection.objects.filter(id=i).exists()]
            if missing:
                raise CommandError(f"Unknown inspection id(s): {', '.join(map(str, missing))}")
        if options["limit"] and not options["pending"]:
            ids = ids[: options["limit"]]
        failures = 0
        for inspection_id in ids:
            try:
                result = compare_inspection(inspection_id, new_revision=options["new_revision"])
                self.stdout.write(f"{inspection_id}: {result.status.value} ({result.summary.defects} defects, "
                                  f"{getattr(result.summary, 'incomplete_findings', 0)} incomplete findings)")
            except ComparisonPersistenceError as exc:
                failures += 1
                self.stderr.write(f"{inspection_id}: not persisted - {exc}")
            except Exception as exc:  # keep processing the remaining inspections
                failures += 1
                self.stderr.write(f"{inspection_id}: comparison failed ({type(exc).__name__})")
        self.stdout.write(f"Processed {len(ids)} inspection(s); {failures} failure(s).")
        if failures:
            raise CommandError(f"{failures} comparison(s) could not be completed; they remain retryable.")
