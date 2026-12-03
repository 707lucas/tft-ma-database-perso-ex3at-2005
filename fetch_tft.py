import os, json, time, subprocess
from collections import defaultdict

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
            print(f"Erreur curl ({res.returncode}): {res.stderr.strip()}")
            time.sleep(2)
    return None

entries = []
for tier in ["SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND"]:
    for div in ["I", "II"]:
        page = get(f"{BASE_PLAT}/tft/league/v1/entries/{tier}/{div}?page=1") or []
        entries.extend(page[:5])
        time.sleep(0.15)

chall = get(f"{BASE_PLAT}/tft/league/v1/challenger?queue=RANKED_TFT") or {}
entries.extend(chall.get("entries", [])[:10])
print(f"Entrées trouvées : {len(entries)}")

match_ids = set()
for e in entries[:45]:
    puuid = e.get("puuid")
    if not puuid and e.get("summonerId"):
        s = get(f"{BASE_PLAT}/tft/summoner/v1/summoners/{e['summonerId']}")
        puuid = s.get("puuid") if s else None
    if puuid:
        mids = get(f"{BASE_ROUTE}/tft/match/v1/matches/by-puuid/{puuid}/ids?start=0&count=8") or []
        match_ids.update(mids)
    time.sleep(0.15)

from itertools import combinations

u_stats = defaultdict(lambda: {
    "g": 0, "p": 0, "t4": 0, "w": 0,
    "stars": [0]*3, "places": [0]*8, "icount": [0]*4,
    "items": defaultdict(lambda: [0, 0, 0, 0]),
    "pairs": defaultdict(lambda: [0, 0, 0, 0]),
    "trios": defaultdict(lambda: [0, 0, 0, 0]),
    "allies": defaultdict(lambda: [0, 0, 0, 0]),
    "traits": defaultdict(lambda: [0, 0, 0, 0])
})
i_stats = defaultdict(lambda: {"g": 0, "p": 0, "t4": 0, "w": 0})
c_stats = defaultdict(lambda: {"g": 0, "p": 0, "t4": 0, "w": 0})
total_boards = 0

for mid in list(match_ids)[:120]:
    m = get(f"{BASE_ROUTE}/tft/match/v1/matches/{mid}")
    time.sleep(0.15)
    if not m or "info" not in m:
        continue
    for part in m["info"].get("participants", []):
        pl = part.get("placement", 8)
        is_t4 = 1 if pl <= 4 else 0
        is_w = 1 if pl == 1 else 0
        total_boards += 1

        raw_traits = [t["name"].split("_")[-1] for t in part.get("traits", []) if t.get("style", 0) >= 1]
        active_traits = sorted([t["name"].split("_")[-1] for t in part.get("traits", []) if t.get("style", 0) >= 2])
        if active_traits:
            cname = " ".join(active_traits[:2])
            c_stats[cname]["g"] += 1
            c_stats[cname]["p"] += pl
            c_stats[cname]["t4"] += is_t4
            c_stats[cname]["w"] += is_w

        board_units = []
        for u in part.get("units", []):
            uname = u.get("character_id", "").split("_")[-1]
            if not uname:
                continue
            board_units.append(uname)
            tier = min(max(u.get("tier", 1), 1), 3) - 1
            items = sorted([it.split("_")[-1] for it in u.get("itemNames", []) if it])
            ic = min(len(items), 3)

            s = u_stats[uname]
            s["g"] += 1; s["p"] += pl; s["t4"] += is_t4; s["w"] += is_w
            s["stars"][tier] += 1
            s["places"][min(max(pl, 1), 8) - 1] += 1
            s["icount"][ic] += 1

            for it in set(items):
                rec = s["items"][it]
                rec[0] += 1; rec[1] += pl; rec[2] += is_t4; rec[3] += is_w

            for p_it in set(combinations(items, 2)):
                pk = "|".join(p_it)
                rec = s["pairs"][pk]
                rec[0] += 1; rec[1] += pl; rec[2] += is_t4; rec[3] += is_w

            if len(items) == 3:
                tk = "|".join(items)
                rec = s["trios"][tk]
                rec[0] += 1; rec[1] += pl; rec[2] += is_t4; rec[3] += is_w

            for tr in set(raw_traits):
                rec = s["traits"][tr]
                rec[0] += 1; rec[1] += pl; rec[2] += is_t4; rec[3] += is_w

            for it in items:
                ist = i_stats[it]
                ist["g"] += 1; ist["p"] += pl; ist["t4"] += is_t4; ist["w"] += is_w

        unique_board = set(board_units)
        for u1 in unique_board:
            for u2 in unique_board:
                if u1 != u2:
                    rec = u_stats[u1]["allies"][u2]
                    rec[0] += 1; rec[1] += pl; rec[2] += is_t4; rec[3] += is_w

def pack_rows(dic, base_avg, min_g=1):
    rows = []
    for k, (g, p, t4, w) in dic.items():
        if g < min_g:
            continue
        avg = p / g
        rows.append([
            k.split("|"),
            g,
            round(avg - base_avg, 2),
            round(avg, 2),
            round(t4 / g * 100, 1),
            round(w / g * 100, 1)
        ])
    rows.sort(key=lambda r: (r[3], -r[1]))
    return rows

out = {"updatedAt": int(time.time() * 1000), "games": total_boards, "champions": {}, "items": {}, "comps": {}}

for k, s in u_stats.items():
    if s["g"] < 2:
        continue
    base_avg = s["p"] / s["g"]
    trios_rows = pack_rows(s["trios"], base_avg, min_g=1)
    best_trio = trios_rows[0][0] if trios_rows else None
    best_avg = trios_rows[0][3] if trios_rows else None

    out["champions"][k] = {
        "games": s["g"],
        "playRate": round(s["g"] / max(total_boards, 1) * 100, 1),
        "avgPlace": round(base_avg, 2),
        "top4": round(s["t4"] / s["g"] * 100, 1),
        "winrate": round(s["w"] / s["g"] * 100, 1),
        "stars": [round(x / s["g"] * 100, 1) for x in s["stars"]],
        "places": [round(x / s["g"] * 100, 1) for x in s["places"]],
        "itemCounts": [round(x / s["g"] * 100, 1) for x in s["icount"]],
        "bis": best_trio,
        "bisAvg": best_avg,
        "tbl": {
            "items": pack_rows(s["items"], base_avg, min_g=1),
            "pairs": pack_rows(s["pairs"], base_avg, min_g=1),
            "trios": trios_rows,
            "units": pack_rows(s["allies"], base_avg, min_g=1),
            "traits": pack_rows(s["traits"], base_avg, min_g=1)
        }
    }

for k, s in i_stats.items():
    if s["g"] >= 3:
        out["items"][k] = {"games": s["g"], "avgPlace": round(s["p"] / s["g"], 2), "top4": round(s["t4"] / s["g"] * 100, 1), "winrate": round(s["w"] / s["g"] * 100, 1)}

for k, s in c_stats.items():
    if s["g"] >= 3:
        out["comps"][k] = {"games": s["g"], "avgPlace": round(s["p"] / s["g"], 2), "top4": round(s["t4"] / s["g"] * 100, 1), "winrate": round(s["w"] / s["g"] * 100, 1)}

if total_boards == 0 or not out["champions"]:
    raise RuntimeError("0 partie récupérée")

with open("stats.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, separators=(",", ":"))

print(f"✅ stats.json complet généré : {len(out['champions'])} champions, {len(out['items'])} objets, {len(out['comps'])} compos ({total_boards} plateaux)")




