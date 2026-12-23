"""Resume durable Golden Reference device jobs after a server restart."""
import time
from django.core.management.base import BaseCommand
from webapp.services import reference_groups


class Command(BaseCommand):
    help = "Resume queued or expired Golden Reference processing jobs."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true", help="Keep checking the queue.")

    def handle(self, *args, **options):
        try:
            while True:
                reference_groups.dispatch()
                reference_groups.wait_for_workers()
                if not options["watch"]:
                    self.stdout.write("Reference queue check complete.")
                    return
                time.sleep(5)
        except KeyboardInterrupt:
            self.stdout.write("Reference queue worker stopped.")
