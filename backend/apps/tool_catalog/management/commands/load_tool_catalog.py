from django.core.management.base import BaseCommand

from apps.tool_catalog.loader import load_catalog


class Command(BaseCommand):
    help = "Load or refresh the versioned tool catalog fixture."

    def add_arguments(self, parser):
        parser.add_argument("--path", default=None, help="Path to tools.yaml")

    def handle(self, *args, **options):
        summary = load_catalog(options.get("path"))
        self.stdout.write(self.style.SUCCESS(f"Tool catalog loaded: {summary}"))
