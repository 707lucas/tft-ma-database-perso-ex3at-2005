import os, json, time, subprocess
from collections import defaultdict
from itertools import combinations

# === RÉGLAGES ===
MIN_TIER = "SILVER"   # Mets "SILVER", "DIAMOND", "MASTER" ou "GRANDMASTER"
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
        if old.get("minTier") == MIN_TIER and "_raw" in old and any("byStar" in u for u in old["_raw"].get("u", {}).values()):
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

strict_filter = MIN_TIER in ("MASTER", "GRANDMASTER")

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
        active_traits = sorted([t["name"].split("_")[-1] for t in part.get("traits", []) if t.get("style", 0) >= 2])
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

def format_bucket(b, stars_arr=None):
    if not b or b["g"] < 1:
        return None
    b_avg = b["p"] / b["g"]
    t_rows = pack_rows(b["trios"], b_avg, min_g=1)
    return {
        "games": b["g"],
        "playRate": round(b["g"] / max(state["totalBoards"], 1) * 100, 1),
        "avgPlace": round(b_avg, 2),
        "top4": round(b["t4"] / b["g"] * 100, 1),
        "winrate": round(b["w"] / b["g"] * 100, 1),
        "stars": stars_arr,
        "places": [round(x / b["g"] * 100, 1) for x in b["places"]],
        "itemCounts": [round(x / b["g"] * 100, 1) for x in b["icount"]],
        "bis": t_rows[0][0] if t_rows else None,
        "bisAvg": t_rows[0][3] if t_rows else None,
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
        sb_fmt = format_bucket(s.get("byStar", {}).get(st_key), stars_pct)
        if sb_fmt:
            entry["byStar"][st_key] = sb_fmt
    out["champions"][k] = entry


for k, (g, p, t4, w) in state["i"].items():
    if g >= 3:
        out["items"][k] = {"games": g, "avgPlace": round(p / g, 2), "top4": round(t4 / g * 100, 1), "winrate": round(w / g * 100, 1)}

for k, (g, p, t4, w) in state["c"].items():
    if g >= 3:
        out["comps"][k] = {"games": g, "avgPlace": round(p / g, 2), "top4": round(t4 / g * 100, 1), "winrate": round(w / g * 100, 1)}

if state["totalBoards"] == 0 or not out["champions"]:
    raise RuntimeError("0 partie récupérée")

with open("stats.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, separators=(",", ":"))

print(f"✅ stats.json ({MIN_TIER}+ | patch {state['patch']}) : {len(out['champions'])} champions, {len(out['items'])} objets, {len(out['comps'])} compos ({state['totalBoards']} plateaux cumulés)")
