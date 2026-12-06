import os, json, time, subprocess
from collections import defaultdict
from itertools import combinations

# === RÉGLAGES ===
MIN_TIER = "EMERALD"   # Mets "SILVER", "DIAMOND", "MASTER" ou "GRANDMASTER"
MAX_MATCHES_PER_RUN = 300  # 300 matchs = 2 400 plateaux ajoutés à chaque exécution
# ================

API_KEY = os.environ.get("RIOT_API_KEY", "").strip()
if not API_KEY:
    raise RuntimeError("Secret RIOT_API_KEY manquant")

BASE_PLAT = "https://" + "euw1" + ".api." + "riotgames" + ".com"
BASE_ROUTE = "https://" + "europe" + ".api." + "riotgames" + ".com"

def get(url):
    for _ in range(3):
        res = subprocess.run(
            ["curl", "-sS", "-m", "15", "-H", f"X-Riot-Token: {API_KEY}", url],
            capture_output=True, text=True
        )
        if res.returncode == 0 and res.stdout.strip():
            try:
                data = json.loads(res.stdout)
                if isinstance(data, dict) and "status" in data:
                    code = data["status"].get("status_code")
                    if code == 429:
                        time.sleep(6)
                        continue
                    print(f"API Riot HTTP {code}: {data['status'].get('message')}")
                    return None
                return data
            except Exception as ex:
                print(f"JSON invalide: {ex}")
                return None
        else:
            time.sleep(2)
    return None

# 1. Récupération des joueurs selon MIN_TIER
entries = []
if MIN_TIER in ("SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND"):
    tiers = ["SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND"]
    start_idx = tiers.index(MIN_TIER)
    for tier in tiers[start_idx:]:
        for div in ["I", "II"]:
            page = get(f"{BASE_PLAT}/tft/league/v1/entries/{tier}/{div}?page=1") or []
            entries.extend(page[:8])
            time.sleep(0.15)

if MIN_TIER in ("SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND", "MASTER"):
    mast = get(f"{BASE_PLAT}/tft/league/v1/master?queue=RANKED_TFT") or {}
    entries.extend(mast.get("entries", [])[:25])

if MIN_TIER in ("SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND", "MASTER", "GRANDMASTER"):
    gm = get(f"{BASE_PLAT}/tft/league/v1/grandmaster?queue=RANKED_TFT") or {}
    entries.extend(gm.get("entries", [])[:25])

chall = get(f"{BASE_PLAT}/tft/league/v1/challenger?queue=RANKED_TFT") or {}
entries.extend(chall.get("entries", [])[:30])

# Résolution des PUUIDs autorisés (strictement >= MIN_TIER)
allowed_puuids = set()
for e in entries[:80]:
    puuid = e.get("puuid")
    if not puuid and e.get("summonerId"):
        s = get(f"{BASE_PLAT}/tft/summoner/v1/summoners/{e['summonerId']}")
        puuid = s.get("puuid") if s else None
        time.sleep(0.1)
    if puuid:
        allowed_puuids.add(puuid)

print(f"Joueurs >= {MIN_TIER} retenus : {len(allowed_puuids)}")

# 2. Chargement de l'historique cumulé existant (sauf si changement de rang ou de patch)
state = {"patch": "", "minTier": MIN_TIER, "seenMatches": [], "totalBoards": 0, "u": {}, "i": {}, "c": {}}
if os.path.exists("stats.json"):
    try:
        with open("stats.json", "r", encoding="utf-8") as f:
            old = json.load(f)
        if old.get("minTier") == MIN_TIER and "_raw" in old and "boards" in old["_raw"] and any("byStar" in u for u in old["_raw"].get("u", {}).values()):
            state = old["_raw"]
            print(f"Reprise du cumul existant ({state['totalBoards']} plateaux déjà enregistrés)")
        else:
            print("Mise à niveau du schéma byStar (1★/2★/3★) : recalcul complet !")

    except Exception:
        pass

seen_set = set(state.get("seenMatches", []))

# 3. Collecte des nouveaux matchs
match_ids = set()
for puuid in list(allowed_puuids)[:60]:
    mids = get(f"{BASE_ROUTE}/tft/match/v1/matches/by-puuid/{puuid}/ids?start=0&count=12") or []
    for mid in mids:
        if mid not in seen_set:
            match_ids.add(mid)
    time.sleep(0.15)

print(f"Nouveaux matchs à analyser : {len(match_ids)}")

def empty_bucket():
    return {"g": 0, "p": 0, "t4": 0, "w": 0, "places": [0]*8, "icount": [0]*4, "items": {}, "pairs": {}, "trios": {}, "allies": {}, "traits": {}}

def get_u(k):
    if k not in state["u"]:
        b = empty_bucket()
        b["stars"] = [0]*3
        b["byStar"] = {"1": empty_bucket(), "2": empty_bucket(), "3": empty_bucket()}
        state["u"][k] = b
    return state["u"][k]

def add_rec(dic, key, pl, t4, w):
    r = dic.setdefault(key, [0, 0, 0, 0])
    r[0] += 1; r[1] += pl; r[2] += t4; r[3] += w

def add_ic(dic, key, pl, t4, w):
    r = dic.setdefault(key, [0, 0, 0, 0])
    r[0] += 1; r[1] += pl; r[2] += t4; r[3] += w

strict_filter = MIN_TIER in ("EMERALD", "DIAMOND", "MASTER", "GRANDMASTER")

for mid in list(match_ids)[:MAX_MATCHES_PER_RUN]:
    m = get(f"{BASE_ROUTE}/tft/match/v1/matches/{mid}")
    time.sleep(0.15)
    if not m or "info" not in m or m["info"].get("tft_set_number") != 19:
        continue

    # Détection changement de patch (ex: 19.1 -> 19.2) => purge automatique
    gv = str(m["info"].get("game_version", ""))
    patch = ".".join(gv.split("Releases/")[-1].split(".")[:2]) if "Releases/" in gv else ""
    if patch and state["patch"] and patch != state["patch"]:
        print(f"Nouveau patch détecté ({state['patch']} -> {patch}) : remise à zéro automatique !")
        state = {"patch": patch, "minTier": MIN_TIER, "seenMatches": [], "totalBoards": 0, "u": {}, "i": {}, "c": {}}
        seen_set.clear()
    if patch:
        state["patch"] = patch

    seen_set.add(mid)
    for part in m["info"].get("participants", []):
        if strict_filter and part.get("puuid") not in allowed_puuids:
            continue

        pl = part.get("placement", 8)
        is_t4 = 1 if pl <= 4 else 0
        is_w = 1 if pl == 1 else 0
        state["totalBoards"] += 1

        raw_traits = [t["name"].split("_")[-1] for t in part.get("traits", []) if t.get("style", 0) >= 1]
        active_traits = sorted([t["name"].split("_")[-1] for t in part.get("traits", []) if t.get("style", 0) >= 2 and "UniqueTrait" not in t.get("name", "")])

        if active_traits:
            cname = " ".join(active_traits[:2])
            add_ic(state["c"], cname, pl, is_t4, is_w)

        board_units = []
        for u in part.get("units", []):
            uname = u.get("character_id", "").split("_")[-1]
            if not uname:
                continue
            board_units.append(uname)
            tier = min(max(u.get("tier", 1), 1), 3) - 1
            items = sorted([it.split("_")[-1] for it in u.get("itemNames", []) if it])
            ic = min(len(items), 3)

            s = get_u(uname)
            if "byStar" not in s:
                s["byStar"] = {"1": empty_bucket(), "2": empty_bucket(), "3": empty_bucket()}
            sb = s["byStar"][str(tier + 1)]

            s["stars"][tier] += 1
            for target_b in (s, sb):
                target_b["g"] += 1; target_b["p"] += pl; target_b["t4"] += is_t4; target_b["w"] += is_w
                target_b["places"][min(max(pl, 1), 8) - 1] += 1
                target_b["icount"][ic] += 1
                for it in set(items):
                    add_rec(target_b["items"], it, pl, is_t4, is_w)
                for p_it in set(combinations(items, 2)):
                    add_rec(target_b["pairs"], "|".join(p_it), pl, is_t4, is_w)
                if len(items) == 3:
                    add_rec(target_b["trios"], "|".join(items), pl, is_t4, is_w)
                for tr in set(raw_traits):
                    add_rec(target_b["traits"], tr, pl, is_t4, is_w)

            for it in items:
                add_ic(state["i"], it, pl, is_t4, is_w)

        unique_board = set(board_units)
        unit_tiers = {u.get("character_id", "").split("_")[-1]: str(min(max(u.get("tier", 1), 1), 3)) for u in part.get("units", []) if u.get("character_id")}
        for u1 in unique_board:
            for u2 in unique_board:
                if u1 != u2:
                    add_rec(get_u(u1)["allies"], u2, pl, is_t4, is_w)
                    add_rec(get_u(u1)["byStar"][unit_tiers[u1]]["allies"], u2, pl, is_t4, is_w)
                            # Sauvegarde compacte du plateau (avec détection Collab)
        collab_num = 0
        for t in part.get("traits", []):
            if "Collab" in t.get("name", "") and t.get("style", 0) >= 1:
                collab_num = t.get("num_units", 0)
                break

        u_list = []
        for u in part.get("units", []):
            un = u.get("character_id", "").split("_")[-1]
            if un:
                its = [it.split("_")[-1] for it in u.get("itemNames", []) if it]
                u_list.append([un, u.get("rarity", 0), its])
        u_list.sort(key=lambda x: (-len(x[2]), -x[1]))
        if len(u_list) >= 5:
            b_list = state.setdefault("boards", [])
            b_list.append([
                pl,
                part.get("level", 8),
                [x[0] for x in u_list],
                {x[0]: x[2] for x in u_list if x[2]},
                active_traits[:2],
                collab_num
            ])
            if len(b_list) > 8000:
                del b_list[:len(b_list) - 8000]

state["seenMatches"] = list(seen_set)[-5000:]


# 4. Génération du stats.json final
def pack_rows(dic, base_avg, min_g=1):
    rows = []
    for k, (g, p, t4, w) in dic.items():
        if g < min_g:
            continue
        avg = p / g
        rows.append([k.split("|"), g, round(avg - base_avg, 2), round(avg, 2), round(t4 / g * 100, 1), round(w / g * 100, 1)])
    rows.sort(key=lambda r: (r[3], -r[1]))
    return rows

out = {
    "updatedAt": int(time.time() * 1000),
    "patch": state["patch"],
    "minTier": MIN_TIER,
    "games": state["totalBoards"],
    "champions": {},
    "items": {},
    "comps": {},
    "_raw": state
}

BIS_MIN_GAMES = 3

def empty_formatted(star=None):
    return {
        "games": 0, "playRate": 0, "avgPlace": None, "top4": None, "winrate": None,
        "stars": [100.0 if star == i else 0.0 for i in (1, 2, 3)] if star else None,
        "places": [0.0] * 8, "itemCounts": [0.0] * 4, "bis": None, "bisAvg": None,
        "tbl": {"items": [], "pairs": [], "trios": [], "units": [], "traits": []}
    }

def format_bucket(b, stars_arr=None, star=None):
    if not b or b["g"] < 1:
        return empty_formatted(star) if star else None
    b_avg = b["p"] / b["g"]
    t_rows = pack_rows(b["trios"], b_avg, min_g=1)
    bis_rows = [r for r in t_rows if r[1] >= BIS_MIN_GAMES]
    return {
        "games": b["g"],
        "playRate": round(b["g"] / max(state["totalBoards"], 1) * 100, 1),
        "avgPlace": round(b_avg, 2),
        "top4": round(b["t4"] / b["g"] * 100, 1),
        "winrate": round(b["w"] / b["g"] * 100, 1),
        "stars": [100.0 if star == i else 0.0 for i in (1, 2, 3)] if star else stars_arr,
        "places": [round(x / b["g"] * 100, 1) for x in b["places"]],
        "itemCounts": [round(x / b["g"] * 100, 1) for x in b["icount"]],
        "bis": bis_rows[0][0] if bis_rows else None,
        "bisAvg": bis_rows[0][3] if bis_rows else None,
        "tbl": {
            "items": pack_rows(b["items"], b_avg, min_g=1),
            "pairs": pack_rows(b["pairs"], b_avg, min_g=1),
            "trios": t_rows,
            "units": pack_rows(b["allies"], b_avg, min_g=1),
            "traits": pack_rows(b["traits"], b_avg, min_g=1)
        }
    }

for k, s in state["u"].items():
    if s["g"] < 2:
        continue
    stars_pct = [round(x / s["g"] * 100, 1) for x in s["stars"]]
    entry = format_bucket(s, stars_pct)
    entry["byStar"] = {}
    for st_key in ("1", "2", "3"):
        entry["byStar"][st_key] = format_bucket(s.get("byStar", {}).get(st_key), star=int(st_key))
    out["champions"][k] = entry


for k, (g, p, t4, w) in state["i"].items():
    if g >= 3:
        out["items"][k] = {"games": g, "avgPlace": round(p / g, 2), "top4": round(t4 / g * 100, 1), "winrate": round(w / g * 100, 1)}

for k, (g, p, t4, w) in state["c"].items():
    if g >= 3:
        out["comps"][k] = {"games": g, "avgPlace": round(p / g, 2), "top4": round(t4 / g * 100, 1), "winrate": round(w / g * 100, 1)}
        # 5. Détection des compos méta (seuil 0.4%) & compos Collab (seuil 0.05%) + rotations Collab
clusters = {}
collab_rot = {}

for entry_b in state.get("boards", []):
    pl, lvl, u_names, u_items, tr_top = entry_b[:5]
    collab_n = entry_b[5] if len(entry_b) > 5 else 0
    is_collab = collab_n >= 3

    core = tuple(sorted(u_names[:6]))
    if len(core) < 5:
        continue

    matched = None
    core_set = set(core)
    for ck, cdata in clusters.items():
        if cdata["is_collab"] == is_collab and len(core_set & set(ck)) >= 5:
            matched = ck
            break
    key = matched or core
    cl = clusters.setdefault(key, {
        "is_collab": is_collab,
        "boards": [],
        "u_cnt": defaultdict(int),
        "it_cnt": defaultdict(int),
        "tr_cnt": defaultdict(int)
    })
    cl["boards"].append((pl, lvl, u_names, u_items))
    for un in u_names:
        cl["u_cnt"][un] += 1
    for un, its in u_items.items():
        for it in its:
            if "Emblem" not in it:
                cl["it_cnt"][it] += 1
    if tr_top:
        cl["tr_cnt"][" ".join(tr_top)] += 1

    # Suivi spécifique des rotations Collab (Sona + partenaires récurrents)
    if is_collab and any("Sona" in u for u in u_names):
        rot_key = tuple(sorted([u for u in u_names if "Sona" not in u][:4]))
        r_matched = None
        for rk in collab_rot:
            if len(set(rot_key) & set(rk)) >= 3:
                r_matched = rk
                break
        rk_final = r_matched or rot_key
        rc = collab_rot.setdefault(rk_final, {"g": 0, "p": 0, "t4": 0, "w": 0, "u_cnt": defaultdict(int)})
        rc["g"] += 1; rc["p"] += pl; rc["t4"] += (1 if pl <= 4 else 0); rc["w"] += (1 if pl == 1 else 0)
        for un in u_names:
            rc["u_cnt"][un] += 1

total_b = len(state.get("boards", []))
min_std = max(10, round(total_b * 0.004))      # 0.4% pour les compos standards
min_collab = max(3, round(total_b * 0.0005))   # 0.05% (8x plus sensible) pour les compos Collab

auto_comps = []
for ck, cl in clusters.items():
    g = len(cl["boards"])
    threshold = min_collab if cl["is_collab"] else min_std
    if g < threshold:
        continue

    avg_p = sum(b[0] for b in cl["boards"]) / g
    t4_p = sum(1 for b in cl["boards"] if b[0] <= 4) / g * 100
    w_p = sum(1 for b in cl["boards"] if b[0] == 1) / g * 100

    top_units = [u for u, _ in sorted(cl["u_cnt"].items(), key=lambda x: -x[1])[:8]]

    # Calcul des items par champion DANS cette compo (Gants de voleur toujours seul)
    u_build_cnt = defaultdict(lambda: defaultdict(int))
    u_itemized_g = defaultdict(int)
    global_prio_cnt = defaultdict(int)

    for b in cl["boards"]:
        for un, its in b[3].items():
            clean_its = [it for it in its if "Emblem" not in it]
            if not clean_its:
                continue
            if any("ThiefsGloves" in it for it in clean_its):
                sig = ("ThiefsGloves",)
            else:
                sig = tuple(sorted(clean_its)[:3])
            u_build_cnt[un][sig] += 1
            if len(clean_its) >= 2 or sig == ("ThiefsGloves",):
                u_itemized_g[un] += 1
            for it in sig:
                global_prio_cnt[it] += 1

    # Top 3 carrys itemisés de la compo et leur BIS spécifique à cette compo
    unit_bis = {}
    carries_sorted = sorted(
        [u for u in top_units if u_itemized_g[u] >= max(2, round(g * 0.18))],
        key=lambda u: -u_itemized_g[u]
    )[:3]
    for cu in carries_sorted:
        best_build = sorted(u_build_cnt[cu].items(), key=lambda x: -x[1])[0][0]
        unit_bis[cu] = list(best_build)

    # Item Priority (sans doublon et Gants de voleur compté comme 1 seul bloc)
    top_items = [it for it, _ in sorted(global_prio_cnt.items(), key=lambda x: -x[1])[:4]]

    top_tr = sorted(cl["tr_cnt"].items(), key=lambda x: -x[1])[0][0] if cl["tr_cnt"] else ""
    main_carry = carries_sorted[0] if carries_sorted else (top_units[0] if top_units else "")
    carry_clean = "".join([c for c in main_carry if not c.isdigit()])
    tr_clean = "".join([c for c in top_tr if not c.isdigit()]).strip()
    prefix = "Collab " if cl["is_collab"] and "Collab" not in tr_clean else ""
    comp_name = f"{prefix}{tr_clean} {carry_clean}".strip() or carry_clean

    # Variantes automatiques (Niveau 9 et Emblème avec nom exact + meilleur porteur)
    alts = []
    lvl9_b = [b for b in cl["boards"] if b[1] >= 9 and len(b[2]) >= 9]
    if len(lvl9_b) >= max(3, round(g * 0.15)):
        extra_cnt = defaultdict(int)
        base_set = set(top_units[:8])
        for b in lvl9_b:
            for u in b[2]:
                if u not in base_set:
                    extra_cnt[u] += 1
        if extra_cnt:
            best_9 = sorted(extra_cnt.items(), key=lambda x: -x[1])[0][0]
            alts.append({
                "type": "lvl9",
                "label": f"Variante Lvl 9 (+{''.join([c for c in best_9 if not c.isdigit()])})",
                "units": top_units[:8] + [best_9]
            })

    emb_b = [b for b in cl["boards"] if any("Emblem" in it for its in b[3].values() for it in its)]
    if len(emb_b) >= max(3, round(g * 0.15)):
        emb_u_cnt = defaultdict(int)
        emb_type_cnt = defaultdict(int)
        emb_holder_cnt = defaultdict(lambda: defaultdict(int))
        for b in emb_b:
            for u in b[2]:
                emb_u_cnt[u] += 1
            for un, its in b[3].items():
                for it in its:
                    if "Emblem" in it:
                        emb_type_cnt[it] += 1
                        emb_holder_cnt[it][un] += 1
        emb_units = [u for u, _ in sorted(emb_u_cnt.items(), key=lambda x: -x[1])[:8]]
        best_emb = sorted(emb_type_cnt.items(), key=lambda x: -x[1])[0][0]
        best_holder = sorted(emb_holder_cnt[best_emb].items(), key=lambda x: -x[1])[0][0]
        emb_clean = "".join([c for c in best_emb if not c.isdigit()]).replace("Emblem", " Emblem").strip()
        holder_clean = "".join([c for c in best_holder if not c.isdigit()])
        alts.append({
            "type": "emb",
            "label": f"Variante Spatule : {emb_clean} (sur {holder_clean})",
            "emb": best_emb,
            "holder": best_holder,
            "units": emb_units
        })

    auto_comps.append({
        "name": comp_name,
        "isCollab": cl["is_collab"],
        "games": g,
        "avgPlace": round(avg_p, 2),
        "top4": round(t4_p, 1),
        "winrate": round(w_p, 1),
        "units": top_units,
        "unitBis": unit_bis,
        "items": top_items,
        "alts": alts
    })


auto_comps.sort(key=lambda x: (x["avgPlace"], -x["games"]))
out["autoComps"] = auto_comps[:35]

out["collabRotations"] = [
    {
        "units": [u for u, _ in sorted(rc["u_cnt"].items(), key=lambda x: -x[1])[:6]],
        "games": rc["g"],
        "avgPlace": round(rc["p"] / rc["g"], 2),
        "top4": round(rc["t4"] / rc["g"] * 100, 1),
        "winrate": round(rc["w"] / rc["g"] * 100, 1)
    }
    for rc in sorted(collab_rot.values(), key=lambda x: (-x["g"], x["p"] / x["g"]))
    if rc["g"] >= 2
][:40]


if state["totalBoards"] == 0 or not out["champions"]:
    raise RuntimeError("0 partie récupérée")

with open("stats.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, separators=(",", ":"))

print(f"✅ stats.json ({MIN_TIER}+ | patch {state['patch']}) : {len(out['champions'])} champions, {len(out['items'])} objets, {len(out['comps'])} compos ({state['totalBoards']} plateaux cumulés)")
