"""Resume durable panel jobs after a restart or run a local queue worker."""
import time

from django.core.management.base import BaseCommand
from webapp.services import panels


class Command(BaseCommand):
    help = "Resume queued panel perception and pending comparisons."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true", help="Keep checking the queue.")

    def handle(self, *args, **options):
        try:
            while True:
                panels.dispatch()
                panels.wait_for_workers()
                panels.resume_comparisons()
                panels.wait_for_workers()
                if not options["watch"]:
                    self.stdout.write("Panel queue check complete.")
                    return
                time.sleep(5)
        except KeyboardInterrupt:
            self.stdout.write("Panel queue worker stopped.")
