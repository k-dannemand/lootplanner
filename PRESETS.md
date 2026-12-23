# LootPlanner: preset → IndividualSimSettings pr. spec (WoW Forever)

Erfaring fra spike S3 (2026-12-23). Alle stier er i github.com/wowsims/forever.

## talentsString-formatet (fælles for alle specs)

`tools/database/talent_string.go` dokumenterer det kanoniske format:
"one digit per talent in tree order, trees joined by '-', trailing zeros and
dashes dropped" — dvs. cifre i proto-feltorden (`proto/<class>.proto`,
message `<Class>Talents`), efterfølgende nuller trimmes pr. træ, tomme
efterfølgende træer droppes (et tomt MIDTERTRÆ bevares som tomt segment, fx
`--005`). Træstørrelser pr. klasse (fra proto-feltnumrene, krydsverificeret
mod repoets egne preset-strenge):

| Klasse   | Træer                          | Størrelser   | Felter |
|----------|--------------------------------|--------------|--------|
| Shaman   | Elemental/Enhancement/Resto    | 16-18-16     | 50     |
| Warlock  | Affliction/Demonology/Destro   | 17-19-16     | 52     |
| Druid    | Balance/Feral Combat/Resto     | 16-20-16     | 52     |

**Empiriske ankere** (tests afhænger af dem):
- `ui/specs/warlock/dps/builds/aff_wrack.build.json`: talentsString
  `25500020135201351-0050203001-05` = Affliction 35/11/5 i proto-orden —
  identisk med Dr Muertas faktiske talenter.
- `ui/specs/druid/feralcat/presets.ts` (Cat/Hybrid): `...-055` =
  natures_focus/heart_of_the_wild(5)/naturalist(5) i proto-orden.

## Warlock (wowsims-spec `warlock/dps`) — presets.ts-konvertering, afprøvet ✅

`ui/specs/warlock/dps/presets.ts` refererer 4 KOMPLETTE build-JSONs, som kan
hentes direkte og i praksis ER IndividualSimSettings minus encounter/simOptions:

```
ui/specs/warlock/dps/builds/aff_wrack.build.json        (Affliction — Dr Muertas build)
ui/specs/warlock/dps/builds/demo_fire_brand.build.json
ui/specs/warlock/dps/builds/demo_shadow_brand.build.json
ui/specs/warlock/dps/builds/destro.build.json
```

Hver fil indeholder `{apiVersion, raidBuffs, partyBuffs, debuffs, player}`
hvor player har equipment (17 items med id+enchant), consumables, buffs,
`warlock`-klasseoptions (summon/armor/sacrificedDemon/soulShards),
talentsString, professions og rotation. Konvertering = præcis hvad
`build_request()` i /opt/pawnscale/pawnscale_job.py allerede gør:

1. Tilføj `encounter` (kan kopieres fra /opt/pawnscale/preraid_settings.json,
   eller Encounter.defaultEncounterProto() med duration 180 / variation 5 som
   feralcat-presetterne bruger).
2. Indpak til sim-request: `{'simOptions': {...}, 'raid': {parties:[{players:[player], buffs: partyBuffs}], buffs: raidBuffs, debuffs}, encounter, 'type': 'SimTypeIndividual'}` — eller giv wowsimcli settings-filen direkte.

**Afprøvet**: aff_wrack.build.json + Dr Muertas talentsString + race
RaceUndead + encounter + 1 iteration kørte grønt gennem `wowsimcli sim`
(raidMetrics returneret). Der findes hverken /api/preset-endpoint i
forever-repoet eller getEncodedUrl-mekanisme — build-JSONs via
raw.githubusercontent.com er den hurtigste vej.

## Druid (wowsims-spec `druid/feralcat`) — ingen build-JSON; siml eller decodelink

`ui/specs/druid/feralcat/` har KUN: `presets.ts` (hardcodede talentsStrings:
Cat `050021-53200032123012125001-055`, Hybrid `050012-50230302123110125011-055`),
`gear_sets/cat.gear.siml` + `hybrid.gear.siml` (gear som item-navne,
resolved af wowsimcli's DB), `apls/adaptive.apl.siml` (rotation) og
`DefaultOptions = FeralCatDruidOptions{assumeBleedActive: true}`.
Player-klassenøglen er `feralCatDruid` (proto/api.proto felt 13), fx:

```json
"feralCatDruid": {"options": {"classOptions": {"assumeBleedActive": true}}}
```

**Afprøvet**: minimal feralcat-settings med Nk Exotics talentsString,
RaceTauren, tomt gear og 1 iteration kørte grønt gennem `wowsimcli sim` —
talentsString-parsing er dermed verificeret; resterende indhold (gear fra
cat.gear.siml, APL fra adaptive.apl.siml) skal samles manuelt.

Reelle veje til fulde settings, hurtigst først:
1. **decodelink**: åbn wowsims.com/forever i browseren, byg/importér
   feral-cat-sim og brug export-linket: `wowsimcli decodelink "<url>"` —
   samme metode som preraid_settings.json for shamanen. Kræver ét
   browserbesøg pr. spec (én gang; gem derefter JSON'en).
2. **SIML-fil**: wowsimcli har hele SIML-værktøjskassen (`siml parse`,
   `siml print`, `siml fmt`, og `siml llm` som skriver en komplet
   SIML-guide med alle proto-typer). En settings-.siml kan referere
   cat.gear.siml og adaptive.apl.siml og valideres med `siml parse`.
3. **Manuel samling** af JSON som i det afprøvede minimal-eksempel +
   gear-ids fra cat.gear.siml (navne → id via `wowsimcli siml parse`).

## Fælder pr. klasse

- **Warlock**: armory-navne matcher proto-navne direkte (snake_case).
  bool-talenter (max_rank 1, ingen talent_max_rank i proto): amplify_curse,
  curse_of_exhaustion, siphon_life, wrack, demonic_sacrifice, fel_domination,
  soul_link, demonic_pact, shadowburn, conflagrate, bane_of_havoc, incinerate.
- **Druid**: seks armory-navne har apostrof — "Nature's X" →
  `natures_x` (fjern apostrof FØR snake_case, ellers `nature_s_x`).
  bool-talenter: natures_splendor, insect_swarm, natures_grace, moonkin_form,
  feral_charge, lacerate, predatory_discipline, leader_of_the_pack,
  primal_bite, shifting_power, bloom, swiftmend, natures_swiftness,
  wild_growth.
- Fælles: brug altid `min(armory_rank, max_rank)`; ukendte armory-talenter
  skal aldrig gættes ind (shaman-erfaringen: forkert feltorden giver
  plausibelt affald).
