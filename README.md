# LootPlanner — WoW Forever group dungeon planner

[![CI](https://github.com/k-dannemand/lootplanner/actions/workflows/ci.yml/badge.svg)](https://github.com/k-dannemand/lootplanner/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

Shows which level-60 dungeons give the biggest total DPS upgrade for the group
(Baron-kd, Dr Muerta, Nk Exotic) — with per-character details. Gear is pulled
automatically from the armory; upgrade value is computed with a **full sim per
candidate item** (wowsimcli, fixed seed 777, 15k iterations), not just Pawn
estimates.

- Output: `www/planner.json` (schema: `lootplanner/publish.py` +
  `tests/test_publish.py`) plus a static web UI in `www/`
- Serve `www/` with any static web server — put it behind auth (e.g. basic
  auth in a reverse proxy), since planner.json reveals your group's gear
  plans.

## Architecture

```
armory (BisBeard worker API, 3 characters)
  → per-class equip validation (equip.py)
  → per-character stat weights (weights.py, gamedata-build-pinned)
  → prefilter (Pawn delta; only candidates ≥ 5 DPS get a full sim)
  → sim engine (sim.py, wowsimcli) + SQLite cache (cache.db)
  → scoring (score.py: best per slot group, gain = max(0, delta))
  → publish (publish.py → www/planner.json) + Discord alert (alert.py)
```

- **Loot source:** WOWTBC.GG page data + ForeverChanges dungeon pages,
  validated against wowsims/gamedata (ID/quality truth). GrunzForever was
  rejected as a loot source. Report: `spike-loot-source.md`.
- **Full sim with cache:** cache key = gear_hash + talents + build + item +
  suffix + slot. Only uncached combinations get simmed. A build change
  (gamedata state.json) invalidates the sim cache → everything re-sims
  (the "heavy night", ~18 min).
- **Known deliberate approximations:** rings/trinkets replace the
  Pawn-weakest of the two (procs are not part of the choice); prefilter
  threshold 5 DPS (anything lower is shown only as a `~` estimate);
  Enhancement is hardcoded as 1H-DW, Feral without offhand/fist.

## Operations

- **Nightly job:** `lootplanner_job.py --nightly` (incremental), run via
  cron. Silent on success; failures write `logs/FAILED.marker`.
- **Manual:** `python3 lootplanner_job.py --nightly` (incremental),
  `--full` (ignore cache), `--mini N --iterations 50` (smoke test),
  `--character eu/<slug>` (single character). Log: stdout + `logs/`.
- **Sanity guards:** minimum baseline DPS per character + Enh Str-EP ~2.2
  check (`characters.json` → `sanity`). Guard failure = publish NOTHING.

## Troubleshooting

| Symptom | Action |
|---|---|
| `sim failed: No item with id …` | A newer build changed IDs — run `python3 -m lootplanner.loot --refresh` and retry |
| planner.json not updated overnight | `logs/FAILED.marker` + `logs/nightly-*.log`; run `--nightly` manually and read the output |
| Weights look like nonsense (e.g. Str-EP ≠ ~2.2 for Enh) | Protocol index error — do NOT touch it; verify the stat enum model against the wowsims proto, per build |
| Empty boss group in loot | Known gaps in `data/cache/loot_audit.json` (15 boss groups) — verify against Wowhead and extend |
| New character | `characters.json` + preset (PRESETS.md) + talentsString table in `character_templates.py`; sanity numbers come from the first baseline sim |

## Adding a dungeon / raid later

`data/dungeon_loot.json` is built by `python3 -m lootplanner.loot`; the
dungeon list is curated in code — add an entry, run with `--refresh`, tests
validate duplicates and slots. Raids: same format, added as new "dungeons".

## Discord alerts

On every publish, the new full-sim results are compared against the previous
publication (`www/.planner_previous.json`, saved automatically before
overwriting). An alert candidate is a (character, dungeon, item) row that is
`simmed: true` with `delta >= group.alert_threshold_dps`
(`characters.json`, default 15) and was NOT `simmed: true` in the previous
publication — i.e. new knowledge, not repeats.

- **Message:** ONE combined message per run, max ~10 lines + `... and N
  more`, format `LootPlanner: N new big upgrades` followed by
  `<character>: +<delta> DPS — <item> (<dungeon>, <boss>)`.
- **Webhook:** the URL is read at runtime from
  `secrets/discord_webhook_url` (chmod 600, gitignored) by
  `lootplanner/alert.py` — it is never hardcoded and must never be
  printed/logged. If the file is missing, the hook is a no-op with a log
  line.
- **Fault tolerance:** webhook failures (4xx/timeout) NEVER block
  publishing — logged as a warning, the rest of the job continues.
- **First run:** without a previous snapshot nothing is sent (nothing to
  compare against), so smoke runs (`--mini`, `--output` elsewhere) cannot
  send alerts.
- **Tests:** `tests/test_alert.py` — mocked transport, no network and no
  URL in tests.

## Issues

Found a bug, a loot gap (boss with no items) or an incorrect set-bonus
flag? Open an issue — the `data/cache/loot_audit.json` gaps are known,
anything else is welcome.
