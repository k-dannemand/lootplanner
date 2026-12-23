"""Parse foreverchanges BiS-tekst (slot-sektioner) og sammenlign med vores pool + planner."""
import json
import re

SLOTS = ['Head', 'Neck', 'Shoulder', 'Back', 'Chest', 'Shirt', 'Tabard',
         'Wrist', 'Hands', 'Waist', 'Legs', 'Feet', 'Finger', 'Trinket',
         'Main Hand', 'Off Hand', 'Two-Hand', 'Ranged', 'Relic', 'Weapon']


def parse_bis(path):
    """Returnér slot -> [itemnavne] fra tekstudsnittet efter 'Head'-sektionen."""
    text = open(path).read()
    # find der hvor BiS-tabellen starter (foerste solit 'Head\n')
    lines = text.split('\n')
    start = None
    for i, line in enumerate(lines):
        if line.strip() == 'Head' and i > 20:
            start = i
            break
    if start is None:
        return {}
    out = {}
    cur = None
    for line in lines[start:start + 200]:
        s = line.strip()
        if not s:
            continue
        if s in SLOTS or re.match(r'^(Finger|Trinket|Head|Neck)\s*$', s):
            cur = s
            out.setdefault(cur, [])
            continue
        if cur is None:
            continue
        # stop ved naeste ikke-item sektion (fx lange tabel-tekster)
        if len(out.get(cur, [])) >= 3:
            cur = None
            continue
        # item-navne: korte linjer uden '+'/'Durability'/'Requires'
        if len(s) <= 60 and not s.startswith(('+', 'Durability', 'Requires', 'Equip', 'Chance', 'Sell', 'Binds', 'Item Level', 'Use:', 'Procs per minute')):
            out[cur].append(s)
    return {k: v for k, v in out.items() if v}


def load_links(path):
    return {l['name']: l['id'] for l in json.load(open(path)) if l.get('id')}


# parse alle tre
results = {}
for spec, txt_path, links_path in [
    ('enh-shaman', 'fc_shaman_enh.txt', 'fc_shaman_enh_links.json'),
    ('affli-warlock', 'fc_warlock_affli.txt', 'fc_warlock_affli_links.json'),
    ('feral-druid', 'fc_druid_feral.txt', 'fc_druid_feral_links.json'),
]:
    bis = parse_bis('/root/.hermes/cache/scratch/' + txt_path)
    ids = load_links('/root/.hermes/cache/scratch/' + links_path)
    for slot, names in bis.items():
        for n in names:
            if n not in ids:
                print(f'ADVARSEL: {spec} {slot}: {n!r} har intet item-link')
    results[spec] = {'bis': bis, 'ids': ids}

# vores pool + planner
pool_ids = {}
for dg in json.load(open('/opt/lootplanner/data/dungeon_loot.json')):
    for b in dg['bosses']:
        for it in b['items']:
            pool_ids[it['id']] = (dg['dungeon'], b['boss'], it['name'])

planner = json.load(open('/opt/lootplanner/www/planner.json'))
planner_items = {}
for dg in planner['dungeons']:
    for p in dg['players']:
        for it in p['items']:
            planner_items.setdefault(it['name'], []).append((p['slug'], dg['dungeon'], round(it['delta'], 1)))

print('\n================== KRYDSTJEK ==================')
for spec, data in results.items():
    print(f'\n--- {spec} ---')
    for slot, names in data['bis'].items():
        for name in names:
            iid = data['ids'].get(name)
            in_pool = iid in pool_ids if iid else '?'
            in_planner = name in planner_items
            tag = []
            if in_pool is True:
                tag.append(f"POOL ({pool_ids[iid][0]})")
            elif in_pool is False:
                tag.append('ikke i pool')
            if in_planner:
                tag.append(f"PLANNER {planner_items[name][0][2]:+} ({planner_items[name][0][1]})")
            print(f'  {slot:<10} {name[:40]:<42} {" | ".join(tag) if tag else "-"}')
