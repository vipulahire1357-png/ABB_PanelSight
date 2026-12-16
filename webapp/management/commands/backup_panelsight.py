from django.core.management.base import BaseCommand, CommandError
from webapp.services.backup import create_backup


class Command(BaseCommand):
    help = "Create a verified backup in a new directory after stopping application writers."

    def add_arguments(self, parser):
        parser.add_argument("--destination", required=True)
        parser.add_argument("--quiesced", action="store_true")

    def handle(self, *args, **options):
        try:
            create_backup(options["destination"], quiesced=options["quiesced"])
        except (ValueError, OSError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write("Verified backup created.")
