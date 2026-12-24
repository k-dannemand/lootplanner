#!/bin/bash
# Group regen — koerer en fuld pipeline for EN dynamisk gruppe (pugs).
# Brug: group_regen.sh <group-id>
#
# Adskilt fra resim_run.sh (main-gruppens wrapper): separat flock pr. gruppe,
# sa shared gruppe-koersler aldrig blokerer main-regen og omvendt.
# Dagsbudget: max 20 gruppe-koerselser globalt (state-fil taelles af
# resim_service ved trigger; her dekrementeres/skrives koersels-log).
set -euo pipefail

ID="${1:?brug: group_regen.sh <group-id>}"
# Worktree-relativ rod (staging-test og prod): scriptets foraeldres foraelder.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
GDIR="$ROOT/data/groups/$ID"
OUT_DIR="$ROOT/www/g/$ID"
LOG="$ROOT/logs/group-$ID-$(date -u +%Y%m%d-%H%M%S).log"
mkdir -p "$OUT_DIR" "$ROOT/logs"

# Gruppe-findes-tjek + flock pr. gruppe (flock paa gruppens meta-fil)
[ -f "$GDIR/meta.json" ] || { echo "group $ID: findes ikke" >&2; exit 2; }
exec 9>"$GDIR/.lock"
flock -n 9 || { echo "group $ID: koerer allerede" >&2; exit 99; }

echo "[$(date -u +%FT%TZ)] group $ID regen starter" >>"$LOG"
cd "$ROOT"

# Job-state pr. gruppe — UI-polling laeser denne (samme skema som main)
python3 - "$ID" "$GDIR" >>"$LOG" 2>&1 <<'PY' || true
import json, sys, datetime
from pathlib import Path
gid, gdir = sys.argv[1], Path(sys.argv[2])
state = {"status": "starting", "started_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
(gdir / "job_state.json").write_text(json.dumps(state), encoding="utf-8")
PY

# Foerste status-opdatering: 'simulating' (cli skriver selv videre via job_state?
# Nej — vi wrapper med egen progress: opdater state foer/efter og laeser cli-log.)
python3 - "$ID" "$GDIR" >>"$LOG" 2>&1 <<'PY' || true
import json, sys, datetime
from pathlib import Path
gid, gdir = sys.argv[1], Path(sys.argv[2])
p = gdir / "job_state.json"
s = json.loads(p.read_text())
s["status"] = "simulating"
s["progress"] = {"phase": "simulating", "sims_done": 0, "sims_total": None}
p.write_text(json.dumps(s), encoding="utf-8")
PY

if python3 lootplanner_job.py \
    --config "$GDIR/config.json" \
    --output "$OUT_DIR/planner.json" >>"$LOG" 2>&1; then
  echo "[$(date -u +%FT%TZ)] group $ID regen OK" >>"$LOG"
else
  rc=$?
  echo "[$(date -u +%FT%TZ)] group $ID regen FEJLEDE (exit $rc)" >>"$LOG"
  python3 - "$ID" "$GDIR" >>"$LOG" 2>&1 <<'PY' || true
import json, sys, datetime
from pathlib import Path
gid, gdir = sys.argv[1], Path(sys.argv[2])
p = gdir / "job_state.json"
s = json.loads(p.read_text())
s["status"] = "failed"
s["finished_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
p.write_text(json.dumps(s), encoding="utf-8")
PY
  exit 1
fi

# Post-regen: auto-kalibre sanity-taersler for dynamiske karakterer
python3 - "$ID" "$ROOT" >>"$LOG" 2>&1 <<'PY' || true
import sys
sys.path.insert(0, sys.argv[2])
from lootplanner.groups import auto_calibrate_sanity
n = auto_calibrate_sanity(sys.argv[1])
print(f"group: auto-calibrated {n} sanity thresholds")
PY

# Slut-status
python3 - "$ID" "$GDIR" >>"$LOG" 2>&1 <<'PY' || true
import json, sys, datetime
from pathlib import Path
gid, gdir = sys.argv[1], Path(sys.argv[2])
p = gdir / "job_state.json"
s = json.loads(p.read_text())
s["status"] = "done"
s["finished_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
p.write_text(json.dumps(s), encoding="utf-8")
PY

# Dagsbudget-tael: en linje pr. koerselse; resim_service taeller ved trigger.
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $ID" >>"$ROOT/logs/group_regen_daily.log"
echo "group $ID: færdig — planner i $OUT_DIR/planner.json"
