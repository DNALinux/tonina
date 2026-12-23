from django.core.management.base import BaseCommand

from apps.s3.mounts import S3MountManager


class Command(BaseCommand):
    help = "Reconcile per-workspace rclone FUSE mounts for S3 storage."

    def add_arguments(self, parser):
        parser.add_argument(
            "--once",
            action="store_true",
            help="Reconcile once and exit.",
        )
        parser.add_argument(
            "--poll-seconds",
            type=float,
            default=None,
            help="Polling interval in seconds (defaults to DNALINUX_S3_MOUNT_POLL_SECONDS).",
        )

    def handle(self, *args, **options):
        manager = S3MountManager(poll_seconds=options.get("poll_seconds"))
        if options["once"]:
            summary = manager.reconcile_once()
            self.stdout.write(
                self.style.SUCCESS(
                    f"S3 mounts reconciled: {len(summary.get('mounts', []))} workspace(s)."
                )
            )
            return
        self.stdout.write("S3 mount manager starting.")
        manager.run_forever()
