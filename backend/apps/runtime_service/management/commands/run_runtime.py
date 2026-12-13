import logging
import time

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.runtime_service.services import (
    adopt_active_containers,
    claim_step,
    process_step,
    reconcile_runs,
    worker_id,
)
from services.podman import PodmanClient

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Claim and execute queued analysis steps (the Runtime Service)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--once",
            action="store_true",
            help="Process at most one step and exit.",
        )
        parser.add_argument(
            "--no-reconcile",
            action="store_true",
            help="Skip the startup reconciliation pass.",
        )

    def handle(self, *args, **options):
        client = PodmanClient()
        self.stdout.write(f"Runtime Service starting as {worker_id()}")
        if not options["no_reconcile"]:
            recovered = reconcile_runs(client)
            self.stdout.write(f"Reconciled {recovered} step(s)")
        if options["once"]:
            adopt_active_containers(client)
            step = claim_step(client)
            if step is None:
                self.stdout.write("No queued steps.")
                return
            self.stdout.write(f"Processing {step.run_id}/{step.step_key}")
            process_step(step.id, client)
            return
        last_adopt = 0.0
        try:
            while True:
                now = time.monotonic()
                if now - last_adopt >= 5:
                    adopted = adopt_active_containers(client)
                    if adopted:
                        self.stdout.write(f"Adopted/finalized {adopted} container(s)")
                    last_adopt = now
                step = claim_step(client)
                if step is None:
                    time.sleep(settings.DNALINUX_RUNTIME_POLL_SECONDS)
                    continue
                self.stdout.write(f"Processing {step.run_id}/{step.step_key}")
                process_step(step.id, client)
        except KeyboardInterrupt:
            self.stdout.write("Runtime Service stopping.")
