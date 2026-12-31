#!/usr/bin/env bash
# Mark the run of a plan as completed, as the Runtime Service would.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
export DNALINUX_DB_PATH=/tmp/dnalinux-e2e/db.sqlite3
export DNALINUX_WORKSPACE_ROOT=/tmp/dnalinux-e2e/workspaces
export PLAN_ID="$1"

cd "$ROOT/backend"
"$ROOT/.venv/bin/python" manage.py shell <<'PY'
import os

from django.utils import timezone

from apps.runs.models import AnalysisRun

run = AnalysisRun.objects.get(plan_id=os.environ["PLAN_ID"])
run.steps.update(status="completed", exit_code=0, log_tail="Analysis complete")
AnalysisRun.objects.filter(pk=run.pk).update(
    status="completed", completed_at=timezone.now()
)
PY
