from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.events.models import EventRecord
from apps.runs.models import RunStep


class Command(BaseCommand):
    help = "Prune old outbox events and clear old run log tails."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=14)
        parser.add_argument("--logs-days", type=int, default=30)
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        now = timezone.now()
        cutoff = now - timedelta(days=options["days"])
        logs_cutoff = now - timedelta(days=options["logs_days"])

        events = EventRecord.objects.filter(created_at__lt=cutoff)
        steps = RunStep.objects.filter(
            completed_at__lt=logs_cutoff,
            status__in=[
                RunStep.Status.COMPLETED,
                RunStep.Status.FAILED,
                RunStep.Status.CANCELLED,
                RunStep.Status.INTERRUPTED,
                RunStep.Status.SKIPPED,
            ],
        ).exclude(log_tail="")

        if options["dry_run"]:
            self.stdout.write(
                f"Would delete {events.count()} events older than {cutoff.isoformat()} "
                f"and clear {steps.count()} log tails older than {logs_cutoff.isoformat()}."
            )
            return

        deleted, _ = events.delete()
        cleared = steps.update(log_tail="")
        self.stdout.write(
            self.style.SUCCESS(
                f"Deleted {deleted} old event(s); cleared {cleared} log tail(s)."
            )
        )
