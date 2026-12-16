"""Audit a read-only SQLite snapshot after migrating only the temporary copy."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default="data/panelsight.sqlite3")
    parser.add_argument("--evidence", default="Inspection History")
    args = parser.parse_args()
    source = Path(args.database).resolve()
    evidence = Path(args.evidence).resolve()
    if not source.is_file():
        parser.exit(1, "The source database does not exist. No changes made.\n")
    try:
        with tempfile.TemporaryDirectory(prefix="panelsight-audit-") as directory:
            copy = Path(directory) / "snapshot.sqlite3"
            with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
                with closing(sqlite3.connect(copy)) as target:
                    original.backup(target)
            os.environ["DJANGO_SETTINGS_MODULE"] = "panelsight.settings"
            os.environ["PANELSIGHT_DEBUG"] = "true"
            import django
            from django.conf import settings
            settings.DATABASES["default"]["NAME"] = str(copy)
            settings.REFERENCE_ROOT = evidence
            settings.MEDIA_ROOT = Path(directory) / "drafts"
            django.setup()
            from django.core.management import call_command
            from webapp.services.integrity_audit import audit_evidence
            from django.db import connection
            call_command("migrate", verbosity=0, interactive=False)
            report = audit_evidence()
            report["snapshot_migrated"] = True
            report["evidence_directory_present"] = evidence.is_dir()
            connection.close()
            print(json.dumps(report, indent=2))
            if not report["ok"]:
                raise SystemExit(1)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(1, f"Snapshot audit failed ({type(exc).__name__}).\n")


if __name__ == "__main__":
    main()
