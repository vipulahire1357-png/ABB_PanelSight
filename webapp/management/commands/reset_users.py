"""Remove login accounts after a verified private backup and attribution preservation."""
import os
from pathlib import Path
import sqlite3
import subprocess

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand, CommandError
from django.db import connections, models, transaction

from webapp.models import (AbsenceVerificationRecord, GenerationDraft, Inspection, InspectionDraft,
                           LoginAttempt, PanelInspectionBatch, RetiredUserAttribution)


def user_relations():
    user_model = get_user_model()
    return [(model, field) for model in apps.get_models()
            for field in model._meta.fields
            if isinstance(field, models.ForeignKey) and field.remote_field.model == user_model]


def authenticated_sessions():
    return [session.pk for session in Session.objects.iterator()
            if "_auth_user_id" in session.get_decoded()]


def check_idle():
    busy = (
        GenerationDraft.objects.filter(state__in=["queued", "processing", "submitting"]).exists()
        or InspectionDraft.objects.filter(state__in=["queued", "processing", "submitting"]).exists()
        or PanelInspectionBatch.objects.filter(state__in=["queued", "processing", "submitting"]).exists()
        or Inspection.objects.filter(comparison_claim__isnull=False).exists()
        or AbsenceVerificationRecord.objects.filter(state="claimed").exists()
    )
    if busy:
        raise CommandError("Inspection or comparison work is pending or processing. Stop writers and resolve it first.")


def private_backup(directory, connection):
    if connection.vendor != "sqlite":
        raise CommandError("This backup procedure requires the configured SQLite database.")
    source = Path(connection.settings_dict["NAME"]).resolve()
    if not source.is_file():
        raise CommandError("The configured database is not a SQLite file.")
    destination = Path(directory).resolve()
    if destination.exists() or not destination.parent.is_dir():
        raise CommandError("The backup directory must be new and its parent must exist.")
    try:
        destination.mkdir(mode=0o700)
        if os.name == "nt":
            identity = subprocess.run(["whoami"], capture_output=True, text=True, check=True).stdout.strip()
            subprocess.run(["icacls", str(destination), "/inheritance:r", "/grant:r",
                            identity + ":(OI)(CI)F", "*S-1-5-18:(OI)(CI)F"],
                           capture_output=True, check=True)
        target = destination / "database.sqlite3"
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as src:
            with sqlite3.connect(target) as dst:
                src.backup(dst)
                if dst.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                    raise ValueError("Backup integrity check failed.")
                if dst.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("Backup foreign key check failed.")
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as exc:
        raise CommandError("Private backup failed. No accounts were removed.") from exc
    return destination


class Command(BaseCommand):
    help = "Remove all login accounts and authenticated sessions after a private backup."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--quiesced", action="store_true", help="Confirm all application writers are stopped.")
        parser.add_argument("--confirm", help="Enter RESET-USERS to authorize deletion.")
        parser.add_argument("--backup-dir", help="New private backup directory, outside application storage.")

    def handle(self, *args, **options):
        user_model = get_user_model()
        relations = user_relations()
        sessions = authenticated_sessions()
        self.stdout.write(f"Accounts: {user_model.objects.count()}; authenticated sessions: {len(sessions)}; "
                          f"total sessions: {Session.objects.count()}")
        for model, field in relations:
            count = model.objects.filter(**{field.name + "__isnull": False}).count()
            self.stdout.write(f"{model._meta.label}.{field.name}: {count}")
        if options["dry_run"]:
            self.stdout.write("Dry run only. No changes made.")
            return
        if not options["quiesced"] or options["confirm"] != "RESET-USERS" or not options["backup_dir"]:
            raise CommandError("Execution requires --quiesced, --confirm RESET-USERS and --backup-dir.")
        connection = connections["default"]
        if connection.vendor != "sqlite":
            raise CommandError("Only the configured SQLite database is supported.")
        with transaction.atomic():
            # Obtain the SQLite writer lock before checking work or taking the snapshot.
            table = connection.ops.quote_name(user_model._meta.db_table)
            pk = connection.ops.quote_name(user_model._meta.pk.column)
            with connection.cursor() as cursor:
                cursor.execute(f"UPDATE {table} SET {pk} = {pk} WHERE 1 = 0")
            check_idle()
            for model, field in relations:
                if model._meta.app_label != "webapp" or not field.null:
                    if model.objects.filter(**{field.name + "__isnull": False}).exists():
                        raise CommandError(f"Cannot safely detach {model._meta.label}.{field.name}; no accounts removed.")
            destination = private_backup(options["backup_dir"], connection)
            for model, field in relations:
                if model._meta.app_label != "webapp" or not field.null:
                    continue
                rows = model.objects.filter(**{field.name + "__isnull": False})
                snapshots = (RetiredUserAttribution(model_label=model._meta.label_lower, record_id=str(pk_value),
                                                    field_name=field.name, username=username)
                             for pk_value, username in rows.values_list("pk", field.name + "__username").iterator())
                RetiredUserAttribution.objects.bulk_create(snapshots, batch_size=500)
                rows.update(**{field.name: None})
            # Clear stale or undecodable sessions as well as authenticated sessions.
            Session.objects.all().delete()
            LoginAttempt.objects.all().delete()
            user_model.objects.all().delete()
            if user_model.objects.exists():
                raise CommandError("Account removal did not complete.")
            with connection.cursor() as cursor:
                cursor.execute("PRAGMA foreign_key_check")
                if cursor.fetchone():
                    raise CommandError("Foreign key validation failed. Changes rolled back.")
        self.stdout.write(self.style.SUCCESS(f"Accounts and authenticated sessions removed. Backup: {destination}"))
