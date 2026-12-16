import json
from django.core.management.base import BaseCommand, CommandError
from webapp.services.integrity_audit import audit_evidence


class Command(BaseCommand):
    help = "Read-only verification of registered evidence and unregistered files. Outputs JSON."

    def handle(self, *args, **options):
        report = audit_evidence()
        self.stdout.write(json.dumps(report, indent=2))
        if not report["ok"]:
            raise CommandError("Evidence audit found issues. No files were changed.")
