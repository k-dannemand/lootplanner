# Raid loot gap-rapport — WoW Forever (tier 1)

Genereret fra WOWTBC page-data (`wowtbc.gg/page-data/warcraftforever/loot-tables/raids/<slug>/page-data.json`)
suppleret med ForeverChanges (`foreverchanges.pro/raids/<slug>`, kun Barrow Deeps og Hyjal Summit —
Onyxia-siden findes ikke dér). `quests`-sektionen er ekskluderet overalt (kvæstbelønninger er ikke
boss-drops; for Onyxia gjaldt det 3×2 fest-kvæst-belønninger, ID 18403/18404/18406).

Validering: identiske regler som dungeon-pipelinen (`lootplanner.loot.filter_rows`) — ID skal findes i
den pinnede gamedata (`data/cache/gamedata/items.txt`), quality ∈ {rare, epic}, slot ∈ SLOT_MAP
(equip-bart) og nonzero stats. Item-navne: gearData-name først, ellers gamedata. `suffixes: []` for
alle (boss-drops er ikke random-suffix i kilderne).

**Pinnede gamedata-build:** samme snapshot som dungeon-pipelinen (data/cache → /opt/lootplanner/data/cache).

## Barrow Deeps (10 spiller)

- Boss-rækker: 10 (9 bosser + "Trash mobs"); ingen boss-række er tom.
- WOWTBC: 119 item-ID'er · ForeverChanges: 109 (heraf en "Boss not known yet"-sektion med 39 items,
  som alle allerede var attribueret til konkrete bosser af WOWTBC — pseudo-bossen er derfor ikke
  med i raid_loot.json, og ingen items gik tabt).
- Kendte items (valideret): **114** i JSON (153 validerede i alt; 39 af ForeverChanges' items lå
  under pseudo-bossen "Boss not known yet" og var alle allerede attribueret til konkrete bosser af
  WOWTBC, så de er ikke duplikeret ind i JSON'en) · Ukendte i gamedata: **0**
- Ekskluderede items (22 unikke):

| ID | Navn | Grund |
|---|---|---|
| 277172 | Corrupted Chillhowl Shard | ikke equip-bart (tier-token/shard, ingen slot-metadata) |
| 277174 | Corrupted Dreadspinner Shard | ikke equip-bart (tier-token/shard) |
| 277175 | Corrupted Tangleclaw Shard | ikke equip-bart (tier-token/shard) |
| 277178 | Corrupted Sorrowful Shard | ikke equip-bart (tier-token/shard) |
| 277179 | Corrupted Amethrax Shard | ikke equip-bart (tier-token/shard) |
| 278963 | Totem of Elders | zero stats i gamedata (relic uden stats — erstattes af bedre relics) |
| 278969 | Idol of Primal Attraction | zero stats i gamedata (relic uden stats) |
| 275985 | Unsullied Owl Statuette | ikke equip-bart (ingen slot-metadata) |
| 279297 | Formula: Libram of Infusion | crafting-recept (ikke equip-bart) |
| 279300 | Formula: Idol of the Ursine Twins | crafting-recept |
| 279302 | Pattern: Outlaw's Collar | crafting-recept |
| 279304 | Pattern: Eternity Pauldrons | crafting-recept |
| 279317 | Pattern: Rime-encrusted Boots | crafting-recept |
| 279318 | Pattern: Fel Cape | crafting-recept |
| 279321 | Schematic: SAF-T Ultra Precision Scope | crafting-recept |
| 279034–279039 | Corrupted Gloves/Leggings of the Warden/Sentinel/Harbinger (6 stk.) | tier-tokens, ikke equip-bare (ingen slot-metadata) |

- Bosser uden kendte items: **ingen**.

## Hyjal Summit (20 spiller)

- Boss-rækker: 14 (13 bosser + "Trash mobs"); ingen boss-række er tom.
- WOWTBC: 234 item-ID'er · ForeverChanges: 184.
- Kendte items (valideret): **241** · Ukendte i gamedata: **0**
- Ekskluderede items (14 unikke):

| ID | Navn | Grund |
|---|---|---|
| 278278 | Libram of the Wild Sky | zero stats i gamedata (relic uden stats) |
| 278440 | Totem of The Undergrove | zero stats i gamedata (relic uden stats) |
| 278460 | Idol of the Wild Court | zero stats i gamedata (relic uden stats) |
| 16665 | Tome of Tranquilizing Shot | quality uncommon (under rare-kravet) |
| 279024–279030 | Corrupted Chestguard/Pauldrons of the Warden/Sentinel/Harbinger (6 stk.) | tier-tokens, ikke equip-bare |
| 279040–279042 | Corrupted Boots of the Warden/Sentinel/Harbinger (3 stk.) | tier-tokens, ikke equip-bare |
| 279301 | Pattern: Elderwild Waistcord | crafting-recept |
| 279313 | Plans: Heavy Thorium Gauntlets | crafting-recept |

- Bosser uden kendte items: **ingen**.

## Onyxia's Lair (40 spiller)

- Boss-rækker: 1 (Onyxia).
- WOWTBC: 20 item-ID'er · ForeverChanges: ingen raid-side (404) — kun WOWTBC-data.
- Kendte items (valideret): **17** · Ukendte i gamedata: **0**
- Ekskluderede items:

| ID | Navn | Grund |
|---|---|---|
| 279031–279033 | Corrupted Helm of the Warden/Sentinel/Harbinger (3 stk.) | tier-tokens, ikke equip-bare |

- Bosser uden kendte items: **ingen**. Kvæst-belønninger (18403/18404/18406, faction-fest-kvæster)
  er ekskluderet med `quests`-sektionen.

## Kendte huller og forbehold

- **Ingen ukendte item-ID'er** i nogen af de tre raids — alle drop-ID'er i kilderne findes i den
  pinnede gamedata. Da Forever skjuler stats til første drop, er tabellerne stadig potentielt
  **partielle**: gearData markere stadig 4 items som uopdagede (266151/266152 "Bough of the World
  Tree" — dog fuldt repræsenteret i gamedata; 18403/18404 er kvæst-items og dermed uden for scope).
  Nye drops kan tilføje items, der ikke er i snapshottet endnu.
- **22 items optræder under to boss-rækker** (fx boss- og trash-drop i ForeverChanges, eller delt
  drop mellem to encounters, fx 278259/278269 mellem Time-Lost Battalion og Council of Thorns).
  Dette følger pipeline-konventionen: "keeping both gamedata-validated rows" — konflikten løses
  ikke ved at slette.
- Relics (totem/idol/libram) med zero stats i gamedata er ekskluderet efter opgavereglen
  "stats 0 → ekskluder". Bemærk: det rammer tre ældre relics, som en planner-bruger potentielt
  kunne equippe; hvis reglen senere lempes, er ID'erne listet ovenfor.
- Tier-tokens ("Corrupted X of the Warden/Sentinel/Harbinger" + boss-shards) er med vilje ikke i
  JSON'en — de er ikke equip-bare items men turn-in-tokens, og pipeline-formatet har ingen
  token-repræsentation. De er bevaret i denne rapport, hvis de skal bruges til en senere
  tier-conversion-funktion.

## Data coverage-vurdering

- **Barrow Deeps: høj.** 153 validerede items på 9 bosser + trash; alle WOWTBC- og FC-items
  validerede; FC tilførte 42 items ud over WOWTBC (mest fuld trash-tabel). Ingen ukendte ID'er.
- **Hyjal Summit: høj.** 241 validerede items på 13 bosser + trash; WOWTBC er den fyldestgørende
  kilde, FC tilføjer primært trash og to delte boss-items. Ingen ukendte ID'er.
- **Onyxia's Lair: middel–høj.** 17 items på 1 boss; klassiske classic-drops (Deathbringer,
  Vis'kag, Ancient Cornerstone Grimoire, Eskhandar's Collar) er alle med, men FC findes ikke, og
  raidet har kun ét encounter — mindre volumen er forventet, ikke et hul.
- Samlet: **372 item-rækker / 350 distinct items i raid_loot.json, 0 ukendte, 0 tomme bosser.** De
  "huller" der findes, er bevidste eksklusioner (tokens, recepter, zero-stat relics, uncommon), ikke
  manglende gamedata.

## Bemærkelsesværdige items (sæt + signatur-drops)

- **Spirit of Eskhandar-sættet** spænder over alle tre raids: Eskhandar's Pelt (18204, Chillhowl,
  Barrow Deeps), Left Claw (18202, Bandalar) + Right Claw (18203, Sylvestris Dusksong, Hyjal),
  Collar (18205, Onyxia) — 4 af sættets dele i tier 1.
- **Scale of the Gods-sættet**: Shard of the Scale (17064, Onyxia trinket) + Bark of the Scale
  (278476, Nythus the Dreambound, Hyjal).
- **Temerabor, Greatsword of Reckoning** (278478, The Wild King, Hyjal) — signatur two-hander.
- **Deceit** (228162, Onyxia, main hand) og **Key to the Kingdom** (228166, Onyxia, two-hand) —
  Onyxias signatur-våben.

## Krav-info (raid-adgang og lockouts)

- **Onyxia's Lair**: kræver Drakefire Amulet i tasken. Horde-kæden slutter hos Rexxar,
  Alliance-kæden hos General Drakkisath.
- **Barrow Deeps** (10 spiller, 8+ bosser) og **Hyjal Summit** (20 spiller, 13 bosser): ingen
  attunement.
- Alle tre raids: level 60, ugentlig lockout. EU-reset: **onsdag 05:00 CET**.
