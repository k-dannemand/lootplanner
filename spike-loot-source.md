# Spike S1 — dungeon → boss → items i WoW Forever

**Dato/build:** 2026-12-23. `wowsims/gamedata/state.json` rapporterer Forever **1.60.1.71619**, hotfixmappe `patches/1.60.1.71619/hotfix-113006+64`.[14] Den nyeste GrunzForever-release er v0.8.0 med build **1.60.1.71346**; den er altså ældre end gamedata.[2]

## Konklusion

**Vælg en hybrid, med WOWTBC.GGs Gatsby `page-data.json` som primær loot-kilde, ForeverChanges som supplerende boss-/drop-kilde, og `wowsims/gamedata` som build-, map-, encounter- og item-sandhed.**[4][5][6]

GrunzForever er nyttig til DB2-metadata, men er **ikke** en emulator-database og indeholder ikke creature→item-loot eller creature→map-spawns.[1]

Den testede union dækker de ti eksplicit efterspurgte dungeon-visninger: Dire Maul East/West/North, Scholomance, Stratholme Live/Undead, LBRS, UBRS samt de to Forever-nye level-60-dungeons **Blackmaw Hold** og **Shaper's Terrace**. WOWTBCs dungeonindeks markerer netop disse to som nye i 50–60-gruppen; Icy Veins' uafhængige oversigt har samme to nye level-60-dungeons.[4][12] ForeverChanges har separate sider for Stratholme Main Gate og Service Gate og server-renderede boss-/item-rækker.[6]

**Item-pool: 580 DISTINCT equipbare rare/epic items** efter validering mod den aktuelle gamedata-build. Det inkluderer boss- og trash-drops, men ikke quest rewards, recipes, ammo, mount eller quest items. **Boss-only er 517.** Poolen opfylder dermed budgettet på cirka 600 for det eksplicitte scope.

Scope-afgrænsning: hvis I også vil medregne **Blackrock Depths (52–60)** og **Sunken Temple (50–60)**, er den tilsvarende validerede union **765**, ikke 580. De to er ikke en del af den konkrete liste i S1-opgaven.

## Hvorfor ikke GrunzForever som loot-kilde?

README beskriver CASC/DB2- og hotfix-ekstraktion, ikke server-side loot-tabeller.[1] Den downloadede v0.8.0-SQLite har 334 tabeller, men de relevante journal-tabeller er tomme, og der findes ikke en creature-loot-tabel med item-ID'er.

| Behov | GrunzForever-tabel/kolonner | Resultat |
|---|---|---|
| Creature→item | **Ingen brugbar tabel.** `CreatureDifficultyTreasure(ID, PlayerConditionID, Field_10_0_0_45141_000, CreatureDifficultyID)` har intet `ItemID`. `ItemSalvageLoot` er profession/salvage, ikke boss-loot. | Kan ikke danne loot. |
| Encounter→item | `JournalEncounterItem` | **0 rækker**; også `JournalEncounter`, `JournalEncounterCreature`, `JournalEncounterSection` og `JournalInstance` er tomme. |
| Creature→zone/map | **Ingen.** `Creature` har navn/displayfelter; `CreatureDifficulty` har `CreatureID`, levels/faction/content tuning, men hverken map eller spawn. | Kan ikke kæde NPC til dungeon. |
| Encounter/boss | `DungeonEncounter(ID, Name_lang, MapID, DifficultyID, OrderIndex, ...)` | Virker til bossnavn→map for klassiske encounters; 365 rækker i v0.8.0. |
| Map→dungeon-navn | `Map(ID, Directory, MapName_lang, InstanceType, MaxPlayers, ExpansionID)` | Virker for klassiske maps. v0.8.0 mangler map-rækkerne 2974/3001 og encounter-rækkerne for Blackmaw/Shaper. |
| Item-metadata | `ItemSparse(ID, OverallQualityID, ItemLevel, RequiredLevel, InventoryType)`, `ItemSearchName(ID, Display_lang)`, `Item(ID, ClassID, SubclassID)` | Virker, men brug hellere nyere `gamedata/items/items.txt`. |
| LFG-navne | `LFGDungeons(Name_lang, MapID, ...)` | Ikke brugbar til mapping: de klassiske rækker har `MapID=0`. |

Eksempel på den Grunz-mapping, som faktisk virker:

```sql
SELECT m.ID AS map_id, m.MapName_lang AS map,
       d.ID AS encounter_id, d.Name_lang AS boss
FROM Map m
JOIN DungeonEncounter d ON d.MapID=m.ID
WHERE m.ID=289
ORDER BY d.OrderIndex
LIMIT 4;
```

```text
map_id  map          encounter_id  boss
289     Scholomance  2805          Kirtonos
289     Scholomance  2804          Jandice Barov
289     Scholomance  2811          Rattlegore
289     Scholomance  2809          Marduk Blackpool
```

Negativ kontrol:

```sql
SELECT count(*) FROM JournalEncounterItem;  -- 0
PRAGMA table_info(CreatureDifficultyTreasure);
-- ID, PlayerConditionID, Field_10_0_0_45141_000,
-- CreatureDifficultyID, _DataSource, _HotfixPushID: ingen ItemID
```

## Valgte kildefelter

### 1. Primær loot-struktur: WOWTBC.GG page-data

For hver dungeon-side hentes:

```text
https://wowtbc.gg/page-data/warcraftforever/loot-tables/dungeons/{slug}/page-data.json
```

De maskinlæsbare felter er:[5]

- `result.pageContext.loot` → første objekt → `dungeon`
- `result.pageContext.loot` → første objekt → `levels`
- `result.pageContext.loot` → første objekt → `new`
- `result.pageContext.loot` → første objekt → `bosses[].name`
- `result.pageContext.loot` → første objekt → `bosses[].items[]` — numeriske item-ID'er
- `result.pageContext.gearData[]` med `id`, `name`, `rarity`, `slot`, `type`, `discovered`, `ilvl`, `source`
- `result.pageContext.loot` → første objekt → `quests` — **ekscluderes** fra drop-poolen.

Fordelen er, at boss→item allerede er normaliseret som JSON og at nye Forever-items bruger deres faktiske nye ID'er. Eksempel: `276069 Gravetoll Gavel` fra Marduk Blackpool; Nether-tooltip bekræfter både ID og dropper.[11]

### 2. Supplement: ForeverChanges server-renderet HTML

ForeverChanges har 35 dungeon-sider og aktuelle live-observationer; klassiske loot-placeringer er delvis markeret som Classic-antagelser.[6][7][8] Parse:

- `<section class="lb-boss">` → boss
- `<h2>` → bossnavn
- `<a href="/item/{id}/...">` → item-ID
- `<span class="lb-name q3|q4">` → kvalitet/navn
- `<span class="lb-type">` → slot/type
- `<span class="lb-chance" title="...">` → observed/Classic-provenance

Dette supplerer særligt separate Stratholme-sider, shared-miniboss-loot og to klassiske items, som WOWTBC ikke havde: `16710 Shadowcraft Bracers` og `16716 Wildheart Belt`. For nye dungeons er ForeverChanges bevidst kun observerede drops og derfor mindre komplet end WOWTBCs dataminede liste.[7][9]

### 3. Build/metadata: wowsims/gamedata

Brug `master` kun efter at have gemt `state.json`; produktion bør pinne commit/build.[3][14]

- `tables/Map.txt`: kort med første linje `{MapID} {navn}`, derefter `MapName_lang`, `InstanceType`, `MaxPlayers`.
- `tables/DungeonEncounter.txt`: `{EncounterID} {navn}`, derefter `MapID`, `DifficultyID`, `OrderIndex`, `Name_lang`.
- `items/items.txt`: `{ItemID} {navn}`, derefter `item      {quality}, {type}, {slot}` og `level     ilvl ..., requires level ...`.

`JournalEncounterItem.txt` er stadig ikke en del af løsningen.

## Forever-nye dungeons og Kith'ix

- **Blackmaw Hold:** dækket. Aktuel gamedata har `Map 2974 Blackmaw Hold` og syv `DungeonEncounter`-rækker: Withermaw, Impaan, Bonesnout, Blackmaw Behemoth, Elder Shaman Bloodmane, Varrox og Unbound Spirit. Loot-unionen har **41** blue+ items inklusive trash.
- **Shaper's Terrace:** dækket. Aktuel gamedata har `Map 3001 The Shaper's Terrace` og 11 encounters. Loot-unionen har **25** blue+ items. `King Op` har ingen blue+ items i de testede kilder og skal bevares med `items: []`, ikke fjernes stille.
- **The Unbinding of Kith'ix:** **ikke repræsenteret** i Grunz v0.8.0, aktuel gamedata `Map`/`DungeonEncounter`, WOWTBCs Forever-dungeonindeks eller ForeverChanges' Forever-dungeonindeks. Der var nul `Kith`-teksthits i den scannede Grunz-SQLite. Blizzards egen oversigt kalder den derimod en **Midnight 12.1.5 single-boss raid**, ikke en Forever level-60-dungeon.[13] Den skal derfor ikke blindt med i denne pool. Hvis den omtalte WCL-zone reelt er en separat Forever-zone, er det et åbent hul: få WCL zone-ID og en selvstændig Forever-loot-kilde før den tilføjes.

## Afprøvet dungeon→boss→items-mapping

Jeg normaliserede kilderne til en lille SQLite med `map`, `encounter`, `item` og `loot_row` og joinede aktuelle gamedata-encounters med loot.

### Blackmaw Hold: map→encounter→loot

```sql
SELECT m.map_id, m.name AS map, e.encounter_id,
       e.name AS encounter, l.boss,
       COUNT(DISTINCT l.item_id) AS items
FROM map m
JOIN encounter e ON e.map_id=m.map_id
JOIN loot_row l ON l.map_id=m.map_id AND l.boss=e.name
WHERE m.map_id=2974
GROUP BY m.map_id,m.name,e.encounter_id,e.name,l.boss,e.order_index
ORDER BY e.order_index;
```

```text
map_id  map            encounter_id  encounter               boss                    items
2974    Blackmaw Hold  3315          Withermaw               Withermaw               3
2974    Blackmaw Hold  3316          Impaan the Imprisoner   Impaan the Imprisoner   3
2974    Blackmaw Hold  3327          Elder Shaman Bloodmane  Elder Shaman Bloodmane  3
2974    Blackmaw Hold  3322          Bonesnout the Unbroken  Bonesnout the Unbroken  3
2974    Blackmaw Hold  3334          Varrox Bleakhoof        Varrox Bleakhoof        3
2974    Blackmaw Hold  3323          Blackmaw Behemoth       Blackmaw Behemoth       3
2974    Blackmaw Hold  3336          Unbound Spirit          Unbound Spirit          3
```

### Scholomance: boss→aktuelle Forever-item-ID'er

```sql
SELECT DISTINCT l.boss, i.item_id, i.name, i.slot, i.quality_name AS quality
FROM loot_row l
JOIN item i USING(item_id)
WHERE l.dungeon='Scholomance' AND l.boss='Marduk Blackpool'
ORDER BY i.item_id;
```

```text
boss              item_id  name                   slot       quality
Marduk Blackpool  14576    Ebon Hilt of Marduk    main hand  rare
Marduk Blackpool  18692    Death Knight Sabatons  feet       rare
Marduk Blackpool  276069   Gravetoll Gavel        two-hand   rare
Marduk Blackpool  276071   The Black Helm         head       rare
```

### Pool- og dækningstjek

```sql
SELECT COUNT(DISTINCT item_id) AS blue_plus_pool FROM loot_row;
-- 580

SELECT COUNT(DISTINCT item_id) AS boss_only_pool
FROM loot_row WHERE boss<>'Trash mobs';
-- 517

SELECT source, COUNT(DISTINCT item_id)
FROM loot_row GROUP BY source;
-- foreverchanges  510
-- wowtbc          578
```

| Dungeon-visning | map_id | DISTINCT blue+ inkl. trash |
|---|---:|---:|
| Blackmaw Hold | 2974 | 41 |
| Dire Maul East | 429 | 48 |
| Dire Maul North | 429 | 42 |
| Dire Maul West | 429 | 56 |
| Lower Blackrock Spire | 229 | 78 |
| Scholomance | 289 | 113 |
| Shaper's Terrace | 3001 | 25 |
| Stratholme (Live) | 329 | 83 |
| Stratholme (Undead) | 329 | 103 |
| Upper Blackrock Spire | 229 | 80 |
| **Global union** | — | **580** |

Per-dungeon-tal kan ikke summeres: samme item kan droppe flere steder, og trash-pools deles.

## Kendte huller og fallback

1. **Ingen autoritativ server-loot-tabel.** Hverken Grunz/DB2 eller encounter-tabellerne beviser live-drops. WOWTBC advarer selv om klassiske/antagede placeringer; ForeverChanges blander observed med Classic-reference. Bevar derfor `source` og `observed|classic|datamined` i et sidecar-felt, også selv om det ikke er i det minimale JSON-skema.
2. **Fire stale rare-ID'er er ekskluderet:** `12588 Bonespike Shoulder`, `13148 Chillpike`, `13950 Detention Strap`, `14543 Darkshade Gloves`. De findes i Classic-arvet loot, men ikke i aktuel `items/items.txt`; stikprøver med Nether giver `404 Entity not found` (bl.a. 12588 og 14543). De må ikke sendes til wowsimcli.
3. **To `discovered=false`-items er verificeret separat:** `18760 Necromantic Band` og `23125 Chains of the Lich`. Nether svarer 200, quality 3 og henholdsvis Death Knight Darkreaver/Balzaphon, så de er med i 580.
4. **Encounter-navne er ikke altid identiske med loot-navne.** Brug aliaser, fx `Kirtonos`↔`Kirtonos the Herald`, `Ras Frostwhisperer`↔`Ras Frostwhisper`, `Balnazzar`↔`Grand Crusader Dathrohan / Balnazzar`. Rare spawns og Trash findes ikke nødvendigvis i `DungeonEncounter`.
5. **Map alene kan ikke splitte wings/sides.** DM deler 429, Strat deler 329, LBRS/UBRS deler 229. Brug dungeon-siden + en kontrolleret boss-partition; ikke `MapID` alene.
6. **Nyt indhold uden items:** behold encounter/boss med tom itemliste og markér `unresolved`, fx King Op. Empty list er ikke bevis for “ingen loot”.
7. **ZugZugDB er ikke en stabil automatiseringsfallback lige nu:** både extractor og direkte `curl` ramte Cloudflare 403/`cf-mitigated: challenge` i testen 2026-12-23. Brug det kun til manuel efterkontrol, hvis adgangen genoprettes.
8. **Nether-tooltip er audit-fallback, ikke discovery:** `https://nether.wowhead.com/forever/tooltip/item/{id}` giver navn, quality og ofte `Dropped by` uden auth; den kan ikke opregne alle items i en zone.[10][11] Brug den på konflikt-ID'er og nye items.

## Parsing-pipeline til `dungeon_loot.json`

1. Gem `state.json`; pin build/commit. Parse `Map.txt`, `DungeonEncounter.txt` og `items/items.txt` til `map`, `encounter`, `item`.
2. Hent WOWTBCs dungeon-indeks og vælg de ti ønskede visninger. Hent hver `page-data.json`; udled boss→item-ID fra første `loot`-objekts `bosses` og metadata fra `gearData`. Ignorer `quests`.
3. Hent de tilsvarende ForeverChanges-sider. Parse `lb-boss`/`lb-row`; brug dem til at splitte Stratholme og supplere shared-/per-boss-loot. Bevar drop-provenance.
4. Normaliser dungeon- og bossnavne med en versioneret alias-/partitionstabel. Sæt `map_id` fra tabellen ovenfor. Tilføj encounters uden loot med `items: []`.
5. Validér hvert ID mod den pinned gamedata-build. Acceptér kun `quality >= rare` og equip-slots (`head`, `neck`, `shoulder`, `back`, `chest`, `wrist(s)`, `hands`, `waist`, `legs`, `feet`, `finger`, `trinket`, våben/off-hand/ranged/relic/thrown). Ekskluder recipes, ammo, mount, book og quest.
6. Unionér på `(dungeon,boss,item_id)` og beregn pool som global `DISTINCT item_id`. Auditér modstridende eller `discovered=false` items med Nether-tooltip; ekskludér ID'er, der ikke findes i aktuel build.
7. Emitér:

```json
[
  {
    "dungeon": "Blackmaw Hold",
    "map_id": 2974,
    "bosses": [
      {
        "boss": "Impaan the Imprisoner",
        "items": [
          {"id": 280056, "name": "Flameslash Crescent", "slot": "two-hand", "quality": "rare"}
        ]
      }
    ]
  }
]
```

8. CI-tjek: JSON-schema, alle ID'er findes i pinned build, ingen stale-ID'er, alle 10 dungeons og forventede maps findes, unresolved bosses rapporteres, og poolen er fortsat ≤600 for dette scope.

## Beslutning

Implementér hybrid-pipelinen nu. **Grunz alene kan ikke besvare S1**, fordi både creature-loot og creature→zone mangler. WOWTBC alene giver 578 valide items, men misser to aktuelle klassiske drops; ForeverChanges alene giver 510 og er ufuldstændig på nye dungeons. Unionen + gamedata-validering giver den bedst testede maskinlæsbare struktur og **580 items**.

## Sources

[1] https://github.com/10igma/GrunzForever
[2] https://api.github.com/repos/10igma/GrunzForever/releases?per_page=100
[3] https://github.com/wowsims/gamedata
[4] https://wowtbc.gg/warcraftforever/loot-tables/dungeons
[5] https://wowtbc.gg/page-data/warcraftforever/loot-tables/dungeons/blackmaw-hold/page-data.json
[6] https://foreverchanges.pro/dungeons
[7] https://foreverchanges.pro/dungeons/blackmaw-hold
[8] https://foreverchanges.pro/dungeons/scholomance
[9] https://foreverchanges.pro/dungeons/shapers-terrace
[10] https://nether.wowhead.com/forever/tooltip/item/280056
[11] https://nether.wowhead.com/forever/tooltip/item/276069
[12] https://www.icy-veins.com/wow-forever/dungeons-overview
[13] https://news.blizzard.com/en-us/article/24295093/midnight-12-1-5-overview-new-adventures-await
[14] https://raw.githubusercontent.com/wowsims/gamedata/master/state.json
