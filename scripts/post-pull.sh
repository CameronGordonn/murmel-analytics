#!/usr/bin/env bash
# Refresh the warehouse after new backups arrive: extract, dbt build, schema check and the health note.
# auto_ai deploy/pull-backups.sh runs $DEST/post-pull.sh (if present and executable) after a pull that brought
# new snapshots. Install once:
#   ln -s ~/repos/murmel-analytics/scripts/post-pull.sh ~/hamlet-backups/post-pull.sh
# Output goes to warehouse/refresh.log; the latest note is warehouse/health.md. Set MURMEL_NTFY_TOPIC to
# also get alerts on your phone (aggregates only, alerts only).
set -uo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
UV="${UV:-$(command -v uv || echo "$HOME/.local/bin/uv")}"
mkdir -p "$ROOT/warehouse"
LOG="$ROOT/warehouse/refresh.log"
cd "$ROOT" || exit 1
{
  echo "== $(date '+%Y-%m-%d %H:%M:%S') refresh"
  timeout 300 "$UV" run --frozen murmel-analytics refresh
  status=$?
  echo "== exit $status"
} >> "$LOG" 2>&1
exit "${status:-1}"
