from django.core.management.base import BaseCommand, CommandError
from webapp.services.backup import restore_backup, verify_backup


class Command(BaseCommand):
    help = "Verify a backup or restore it into a new isolated directory."

    def add_arguments(self, parser):
        parser.add_argument("--source", required=True)
        parser.add_argument("--destination", help="New isolated directory. Omit to verify only.")

    def handle(self, *args, **options):
        try:
            if options["destination"]:
                restore_backup(options["source"], options["destination"])
            else:
                verify_backup(options["source"])
        except (ValueError, OSError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write("Backup integrity verified.")
