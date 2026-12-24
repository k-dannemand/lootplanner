#!/bin/bash
# Wrapper for LootPlanner job runs - manual (resim API) og nightly (cron)
# deler denne wrapper: faelles flock-laas + faelles job_state.json (status).
set -u
WHO="${1:-manual}"
# Worktree-relativ rod (staging-test og prod): scriptets foraeldres foraelder.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOGDIR="$ROOT/logs"
LOCK="$LOGDIR/job.lock"
mkdir -p "$LOGDIR"
exec 9>"$LOCK"
if ! flock -n 9; then
  echo "$(date -u +%FT%TZ) $WHO: flock optaget af anden koersel - springer over" >>"$LOGDIR/resim-api.log"
  exit 99
fi

python3 - "$WHO" <<'PY'
import json, sys
from datetime import datetime, timezone
from pathlib import Path
state = {
    'started_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
    'finished_at': None,
    'exit_code': None,
    'trigger': sys.argv[1],
}
Path('/opt/lootplanner/logs/job_state.json').write_text(json.dumps(state))
PY

cd "$ROOT" || exit 1
RC=0
python3 lootplanner_job.py --nightly >>"$LOGDIR/run-$(date -u +%Y%m%d).log" 2>&1 || RC=$?

python3 - "$RC" <<'PY'
import json, sys
from datetime import datetime, timezone
from pathlib import Path
p = Path('/opt/lootplanner/logs/job_state.json')
try:
    state = json.loads(p.read_text())
except (OSError, ValueError):
    state = {}
state['finished_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
state['exit_code'] = int(sys.argv[1])
p.write_text(json.dumps(state))
PY
exit "$RC"
