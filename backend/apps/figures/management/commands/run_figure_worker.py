import time

from django.core.management.base import BaseCommand
from django.conf import settings

from apps.figures.worker import process_next_run


class Command(BaseCommand):
    help = "Run submitted authored-figure jobs in the isolated sandbox."

    def add_arguments(self, parser):
        parser.add_argument(
            "--once",
            action="store_true",
            help="Process at most one queued run and exit.",
        )

    def handle(self, *args, **options):
        if not settings.DNALINUX_FIGURES_ENABLED:
            self.stderr.write("Authored figure workflows are disabled.")
            return
        if options["once"]:
            processed = process_next_run()
            self.stdout.write("processed" if processed else "idle")
            return
        while True:
            try:
                process_next_run()
            except Exception as exc:  # noqa: BLE001 - keep the worker alive
                self.stderr.write(f"Figure worker error: {type(exc).__name__}: {exc}")
            time.sleep(settings.DNALINUX_FIGURES_POLL_SECONDS)
