import os, json, time, subprocess, urllib.parse
from collections import defaultdict

GAME_NAME = "Lucasor"
TAG_LINE = "5869"
BASE_PLAT = "https://" + "euw1" + ".api." + "riotgames" + ".com"
BASE_ROUTE = "https://" + "europe" + ".api." + "riotgames" + ".com"

API_KEY = os.environ.get("RIOT_API_KEY", "").strip()
if not API_KEY:
    raise RuntimeError("Secret RIOT_API_KEY manquant")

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
        time.sleep(2)
    return None

# 1. Récupération du compte Riot (PUUID)
gn = urllib.parse.quote(GAME_NAME)
tl = urllib.parse.quote(TAG_LINE)
acc = get(f"{BASE_ROUTE}/riot/account/v1/accounts/by-riot-id/{gn}/{tl}")
if not acc or "puuid" not in acc:
    raise RuntimeError(f"Compte introuvable : {GAME_NAME}#{TAG_LINE}")
puuid = acc["puuid"]

# 2. Récupération du rang classé TFT (EUW)
league = get(f"{BASE_PLAT}/tft/league/v1/by-puuid/{puuid}") or []
ranked = next((q for q in league if q.get("queueType") == "RANKED_TFT"), None)
rank_info = {
    "tier": ranked.get("tier", "UNRANKED") if ranked else "UNRANKED",
    "rank": ranked.get("rank", "") if ranked else "",
    "lp": ranked.get("leaguePoints", 0) if ranked else 0,
    "wins": ranked.get("wins", 0) if ranked else 0,
    "losses": ranked.get("losses", 0) if ranked else 0,
}

# 3. Chargement de l'historique existant pour cumuler les matchs sans doublon
prev_matches = {}
if os.path.exists("my_profile.json"):
    try:
        with open("my_profile.json", "r", encoding="utf-8") as f:
            old = json.load(f)
        for m in old.get("matches", []):
            prev_matches[m["id"]] = m
    except Exception:
        pass

# 4. Récupération des 40 derniers matchs Set 19
mids = get(f"{BASE_ROUTE}/tft/match/v1/matches/by-puuid/{puuid}/ids?start=0&count=40") or []
for mid in mids:
    if mid in prev_matches:
        continue
    m = get(f"{BASE_ROUTE}/tft/match/v1/matches/{mid}")
    time.sleep(0.15)
    if not m or "info" not in m or m["info"].get("tft_set_number") != 19:
        continue
    info = m["info"]
    me = next((p for p in info.get("participants", []) if p.get("puuid") == puuid), None)
    if not me:
        continue

    traits = []
    for t in me.get("traits", []):
        if t.get("style", 0) >= 1:
            traits.append({
                "name": t["name"].split("_")[-1],
                "num": t.get("num_units", 1),
                "style": t.get("style", 1)
            })
    traits.sort(key=lambda x: (-x["style"], -x["num"]))

    units = []
    for u in me.get("units", []):
        uname = u.get("character_id", "").split("_")[-1]
        if not uname:
            continue
        items = [it.split("_")[-1] for it in u.get("itemNames", []) if it]
        units.append({
            "name": uname,
            "tier": min(max(u.get("tier", 1), 1), 3),
            "rarity": u.get("rarity", 0),
            "items": items
        })
    units.sort(key=lambda x: (-len(x["items"]), -x["tier"], -x["rarity"]))

    prev_matches[mid] = {
        "id": mid,
        "ts": info.get("game_datetime", 0),
        "dur": round(info.get("game_length", 0)),
        "queue": info.get("queue_id", 1100),
        "place": me.get("placement", 8),
        "lvl": me.get("level", 1),
        "gold": me.get("gold_left", 0),
        "lastRound": me.get("last_round", 0),
        "dmg": me.get("total_damage_to_players", 0),
        "traits": traits,
        "units": units
    }

matches = sorted(prev_matches.values(), key=lambda x: x["ts"], reverse=True)[:100]

# 5. Agrégation des stats personnelles (Unités, Carries, Objets, Traits, Tags, Style)
u_agg = defaultdict(lambda: list((0, 0, 0, 0)))
c_agg = defaultdict(lambda: list((0, 0, 0, 0)))
i_agg = defaultdict(lambda: list((0, 0, 0, 0)))
t_agg = defaultdict(lambda: list((0, 0, 0, 0)))

ad_items = {"BFSword", "InfinityEdge", "LastWhisper", "Deathblade", "GiantSlayer", "RunaansHurricane", "GuinsoosRageblade", "TitansResolve", "SteraksGage", "Bloodthirster", "KrakensFury"}
ap_items = {"NeedlesslyLargeRod", "JeweledGauntlet", "RabadonsDeathcap", "ArchangelsStaff", "BlueBuff", "SpearOfShojin", "NashorsTooth", "Morellonomicon", "VoidStaff", "HextechGunblade"}
tank_items = {"WarmogsArmor", "GargoyleStoneplate", "SunfireCape", "BrambleVest", "DragonsClaw", "ProtectorsVow", "SteadfastHeart", "Evenshroud", "IonicSpark", "Crownguard", "AdaptiveHelm"}

ad_cnt = ap_cnt = tank_cnt = dmg_cnt = 0
comp_sigs = set()

for m in matches:
    pl = m["place"]
    t4 = 1 if pl <= 4 else 0
    w = 1 if pl == 1 else 0
    sig = tuple(sorted([u["name"] for u in m["units"] if len(u["items"]) >= 2][:2]))
    if sig:
        comp_sigs.add(sig)

    for tr in m["traits"]:
        r = t_agg[tr["name"]]
        r[0] += 1; r[1] += pl; r[2] += t4; r[3] += w

    for u in m["units"]:
        r = u_agg[u["name"]]
        r[0] += 1; r[1] += pl; r[2] += t4; r[3] += w
        if len(u["items"]) >= 2:
            rc = c_agg[u["name"]]
            rc[0] += 1; rc[1] += pl; rc[2] += t4; rc[3] += w
        for it in u["items"]:
            ri = i_agg[it]
            ri[0] += 1; ri[1] += pl; ri[2] += t4; ri[3] += w
            if it in ad_items: ad_cnt += 1; dmg_cnt += 1
            if it in ap_items: ap_cnt += 1; dmg_cnt += 1
            if it in tank_items: tank_cnt += 1

def format_table(dic):
    rows = []
    for k, (g, p, t4, w) in dic.items():
        rows.append({
            "name": k,
            "games": g,
            "avg": round(p / g, 2),
            "top4": round(t4 / g * 100, 1),
            "win": round(w / g * 100, 1)
        })
    rows.sort(key=lambda x: (-x["games"], x["avg"]))
    return rows

recent20 = matches[:20]
tags = []
if recent20:
    if sum(1 for m in recent20 if m["place"] <= 4) >= 12:
        tags.append("Série De Top 4")
    if sum(1 for m in recent20 if m["place"] == 1) >= 4:
        tags.append("Série De Victoires")
    if sum(m["gold"] for m in recent20) / len(recent20) >= 12:
        tags.append("Bonne Économie")
    if sum(m["lvl"] for m in recent20) / len(recent20) >= 8.5:
        tags.append("Fin De Partie")
    top_carries = format_table(c_agg)[:2]
    for tc in top_carries:
        clean_c = "".join([ch for ch in tc["name"] if not ch.isdigit()])
        tags.append(f"Maître De {clean_c}")

flex_pct = min(100, round(len(comp_sigs) / max(len(matches), 1) * 100))
tank_pct = round(tank_cnt / max(tank_cnt + dmg_cnt, 1) * 100)
ad_pct = round(ad_cnt / max(ad_cnt + ap_cnt, 1) * 100)

out = {
    "updatedAt": int(time.time() * 1000),
    "riotId": f"{GAME_NAME}#{TAG_LINE}",
    "region": "EUW",
    "rank": rank_info,
    "tags": tags,
    "playstyle": {"flexible": flex_pct, "tank": tank_pct, "ad": ad_pct},
    "tables": {
        "units": format_table(u_agg),
        "carries": format_table(c_agg),
        "items": format_table(i_agg),
        "traits": format_table(t_agg)
    },
    "matches": matches
}

with open("my_profile.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, separators=(",", ":"))

print(f"✅ my_profile.json généré pour {GAME_NAME}#{TAG_LINE} : {len(matches)} matchs Set 19 ({rank_info['tier']} {rank_info['rank']} {rank_info['lp']} LP)")
