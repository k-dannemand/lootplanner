# LootPlanner — WoW Forever gruppe-dungeon planner

Viser hvilke level-60 dungeons der giver det største samlede DPS-upgrade for
gruppen (Baron-kd, Dr Muerta, Nk Exotic) — og detaljer pr. person. Gear hentes
automatisk fra armory; upgrade-værdi beregnes med **fuld sim pr. kandidat-item**
(wowsimcli, fast seed 777, 15k iterationer), ikke kun Pawn-estimates.

- Web (lokal): `http://<app-server>:8080` — basic auth (ét delt login),
  credential i secret manager vault "Hermes", item `<your-domain> - baron-kd`
- Web (offentlig, når DNS+NPM er sat op): `https://<your-domain>`
- Data: `www/planner.json` (skema: `lootplanner/publish.py` + `tests/test_publish.py`)

## Arkitektur

```
armory (BisBeard worker-API, 3 karakterer)          nightly 02:00 UTC (cron e70938b073a3)
  → equip-validering pr. klasse (equip.py)          + dagtids-check 08:15 (cron a8f17cd6eb7a)
  → stat-vægte pr. karakter (weights.py, gamedata-build-pinned)
  → prefilter (Pawn-delta; kun kandidater ≥ 5 DPS fuld-simmes)
  → sim-engine (sim.py, wowsimcli) + SQLite-cache (cache.db)
  → scoring (score.py: bedste pr. slot-gruppe, gain = max(0, delta))
  → publish (publish.py → www/planner.json) + Discord-alert (alert.py)
  → Caddy :8080 (auth) ← NPM <proxy> (TLS) ← Cloudflare DNS <your-domain>
```

- **Loot-kilde:** WOWTBC.GG page-data + ForeverChanges dungeon-sider, valideret
  mod wowsims/gamedata (ID/kvalitet-sandhed). GrunzForever er afvist som
  loot-kilde. Rapport: `spike-loot-source.md`.
- **Fuld sim med cache:** cache-nøgle = gear_hash + talents + build + item +
  suffix + slot. Kun uncached kombinationer simmes. Build-skift (gamedata
  state.json) rygger sim-cachen → alt re-simmes (den "tunge nat", ~18 min).
- **Kendte bevidste tilnærmelser:** ringe/trinkets erstatter Pawn-svageste af de
  to (procs indgår ikke i valget); prefilter-tærskel 5 DPS (lavere vises kun som
  `~`-estimate); Enhancement hardcoded som 1H-DW, Feral uden offhand/fist.

## Drift

- **Natteligt job:** cron `e70938b073a3` kl. 02:00 UTC — `lootplanner_job.py
  --nightly`. Tavs ved succes; fejl skriver `logs/FAILED.marker`.
- **Dagtids-check:** cron `a8f17cd6eb7a` kl. 08:15 UTC — melder i chatten KUN
  ved `FAILED.marker` eller planner.json > 30 t gammel.
- **Manuelt:** `python3 lootplanner_job.py --nightly` (incrementel),
  `--full` (ignorér cache), `--mini N --iterations 50` (smoketest),
  `--character eu/<slug>` (én karakter). Log: stdout + `logs/`.
- **Sanity-guards:** baseline-DPS-min pr. karakter + Enh Str-EP ~2.2-tjek
  (`characters.json` → `sanity`). Guard-fejl = publicér INTET.

## Fejlfinding

| Symptom |handling|
|---|---|
| `sim fejlede: No item with id …` | Nyere build har ændret ID'er — kør `python3 -m lootplanner.loot --refresh` og igen |
| planner.json ikke opdateret i nat | `logs/FAILED.marker` + `logs/nightly-*.log`; kør `--nightly` manuelt og læs output |
| Vægte ligner vrøvl (fx Str-EP ≠ ~2.2 for Enh) | Protokol-index-fejl — ranrør IKKE; se `wow-forever`-skillens Stat-enum-pitfall, verifikér mod proto |
| Tom boss-gruppe i loot | Kendte huller i `data/cache/loot_audit.json` (15 bossgrupper) — verificér mod Wowhead og udvid |
| Ny karakter | `characters.json` + preset (PRESETS.md) + talentsString-tabel i `character_templates.py`; sanity-tal findes ved første baseline-sim |

## Tilføj dungeon / raid senere

`data/dungeon_loot.json` bygges af `python3 -m lootplanner.loot`; dungeonlisten
er kurateret i koden — tilføj entry, kør med `--refresh`, tests validerer
dubletter og slots. Raids: samme format, tilføjes som nye "dungeons".

## Hosting

`docs/deploy.md` — Caddy :8080 (auth, `/etc/caddy/Caddyfile`) bag NPM <proxy>.
Tilbageværende: Cloudflare A-record + NPM proxy host (se deploy.md).

## Discord-alerts

Ved hver publicering sammenlignes de nye fuld-sim-resultater med forrige
publicering (`www/.planner_previous.json`, gemmes automatisk før
overskrivning). En kandidat til alert er en (karakter, dungeon, item)-række
der er `simmed: true` med `delta >= group.alert_threshold_dps`
(`characters.json`, default 15) og som IKKE var `simmed: true` i forrige
publicering — altså ny viden, ikke gentagelser.

- **Besked:** ÉN samlet besked pr. kørsel, max ~10 linjer + `... og N flere`,
  format `LootPlanner: N nye store upgrades` efterfulgt af
  `<karakter>: +<delta> DPS — <item> (<dungeon>, <boss>)`.
- **Webhook:** URL'en læses ved runtime fra `secrets/discord_webhook_url`
  (chmod 600) af `lootplanner/alert.py` — den er aldrig hardcoded og må
  aldrig printes/logges. Mangler filen, er hooken no-op med en log-linje.
- **Fejltolerance:** webhook-fejl (4xx/timeout) fælder ALDRIG publicering —
  logges som advarsel, resten af jobbet fortsætter.
- **Første kørsel:** uden forrige snapshot sendes ingenting (intet at
  sammenligne med), så smoke-runs (`--mini`, `--output` et andet sted) kan
  ikke sende alerts.
- **Tests:** `tests/test_alert.py` — mocket transport, ingen netværk og ingen
  URL i tests.
