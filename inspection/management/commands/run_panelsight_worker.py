"""Persistent, single-process worker for queued image inference jobs."""
import logging
import os
import time

from django.core.management.base import BaseCommand, CommandError
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from inspection.models import Inspection, ReferenceGenerationJob

log = logging.getLogger("panelsight.worker")


def _claim_reference_job():
    with transaction.atomic():
        job = ReferenceGenerationJob.objects.filter(status=ReferenceGenerationJob.Status.QUEUED).order_by(
            "created_at"
        ).first()
        if job is None:
            return None
        changed = ReferenceGenerationJob.objects.filter(
            uid=job.uid, status=ReferenceGenerationJob.Status.QUEUED
        ).update(status=ReferenceGenerationJob.Status.RUNNING, started_at=timezone.now(), error="")
        if not changed:
            return None
    return ReferenceGenerationJob.objects.get(uid=job.uid)


def _claim_inspection():
    with transaction.atomic():
        inspection = Inspection.objects.filter(verdict=Inspection.Verdict.PENDING).order_by("created_at").first()
        if inspection is None:
            return None
        changed = Inspection.objects.filter(
            uid=inspection.uid, verdict=Inspection.Verdict.PENDING
        ).update(verdict=Inspection.Verdict.RUNNING, started_at=timezone.now(), error="")
        if not changed:
            return None
    return Inspection.objects.get(uid=inspection.uid)


class Command(BaseCommand):
    help = "Process queued PanelSight reference-generation and inspection jobs."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Process available work, then exit.")
        parser.add_argument("--poll-seconds", type=float, default=1.0)
        parser.add_argument("--max-jobs", type=int, default=0, help="Stop after N jobs; 0 means no limit.")

    def handle(self, *args, **options):
        lock = self._acquire_process_lock()
        try:
            self._recover_interrupted_jobs()
            processed = 0
            self.stdout.write("PanelSight worker ready. Stop with Ctrl+C.")
            while True:
                job = _claim_reference_job()
                inspection = None
                if job is not None:
                    self._run_reference_job(job)
                    processed += 1
                else:
                    inspection = _claim_inspection()
                    if inspection is not None:
                        self._run_inspection(inspection)
                        processed += 1
                if options["max_jobs"] and processed >= options["max_jobs"]:
                    return
                if options["once"] and job is None and inspection is None:
                    return
                if job is None and inspection is None:
                    time.sleep(max(0.1, options["poll_seconds"]))
        finally:
            self._release_process_lock(lock)

    def _acquire_process_lock(self):
        lock_path = settings.BASE_DIR / "data" / "panelsight_worker.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        handle = lock_path.open("a+b")
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, BlockingIOError):
            handle.close()
            raise CommandError("Another PanelSight worker is already running.") from None
        return handle

    @staticmethod
    def _release_process_lock(handle):
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()

    def _recover_interrupted_jobs(self):
        refs = ReferenceGenerationJob.objects.filter(status=ReferenceGenerationJob.Status.RUNNING).update(
            status=ReferenceGenerationJob.Status.QUEUED, started_at=None
        )
        inspections = Inspection.objects.filter(verdict=Inspection.Verdict.RUNNING).update(
            verdict=Inspection.Verdict.PENDING, started_at=None
        )
        if refs or inspections:
            self.stdout.write(f"Requeued stale work: {refs} reference jobs, {inspections} inspections.")

    def _run_reference_job(self, job):
        try:
            from inspection.reference_generation import generate_job_observations

            result = generate_job_observations(job)
            ReferenceGenerationJob.objects.filter(uid=job.uid, status=ReferenceGenerationJob.Status.RUNNING).update(
                observations=result, provider=result.get("provider", ""), provider_model=result.get("model", ""),
                status=ReferenceGenerationJob.Status.NEEDS_REVIEW, completed_at=timezone.now(), error="",
            )
            from inspection.archive import write_reference_job_archive
            write_reference_job_archive(ReferenceGenerationJob.objects.select_related("project").get(uid=job.uid), result)
            self.stdout.write(f"Reference job {job.uid} is ready for review.")
        except Exception as exc:
            ReferenceGenerationJob.objects.filter(uid=job.uid).update(
                status=ReferenceGenerationJob.Status.FAILED, completed_at=timezone.now(),
                error=f"{type(exc).__name__}: {exc}"[:750],
            )
            log.exception("Reference generation failed for job %s", job.uid)

    def _run_inspection(self, inspection):
        from inspection.archive import write_archive, write_session_archive
        from inspection.engine import run_inspection

        result = run_inspection(inspection)
        try:
            write_archive(result)
            if result.session_id:
                write_session_archive(result.session)
        except Exception as exc:
            result.notes = (result.notes + "\n" if result.notes else "") + f"Evidence archive export failed: {type(exc).__name__}"
            result.save(update_fields=["notes"])
            log.exception("Archive export failed for inspection %s", result.uid)
        self.stdout.write(f"Inspection {result.uid} completed: {result.verdict}.")
