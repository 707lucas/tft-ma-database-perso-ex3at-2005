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

print(f"Matchs uniques trouvés : {len(match_ids)}")



u_stats = defaultdict(lambda: {"g": 0, "p": 0, "t4": 0, "w": 0, "stars": [0]*3, "places": [0]*8, "icount": [0]*4, "trios": defaultdict(lambda: [0, 0])})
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

        active_traits = sorted([t["name"].split("_")[-1] for t in part.get("traits", []) if t.get("style", 0) >= 2])
        if active_traits:
            cname = " ".join(active_traits[:2])
            c_stats[cname]["g"] += 1
            c_stats[cname]["p"] += pl
            c_stats[cname]["t4"] += is_t4
            c_stats[cname]["w"] += is_w

        for u in part.get("units", []):
            uname = u.get("character_id", "").split("_")[-1]
            if not uname:
                continue
            tier = min(max(u.get("tier", 1), 1), 3) - 1
            items = [it.split("_")[-1] for it in u.get("itemNames", []) if it]
            ic = min(len(items), 3)

            s = u_stats[uname]
            s["g"] += 1; s["p"] += pl; s["t4"] += is_t4; s["w"] += is_w
            s["stars"][tier] += 1
            s["places"][min(max(pl, 1), 8) - 1] += 1
            s["icount"][ic] += 1

            if len(items) == 3:
                trio_key = "|".join(sorted(items))
                s["trios"][trio_key][0] += 1
                s["trios"][trio_key][1] += pl

            for it in items:
                ist = i_stats[it]
                ist["g"] += 1; ist["p"] += pl; ist["t4"] += is_t4; ist["w"] += is_w

out = {"updatedAt": int(time.time() * 1000), "games": total_boards, "champions": {}, "items": {}, "comps": {}}

for k, s in u_stats.items():
    if s["g"] < 3:
        continue
    best_trio, best_avg = None, 9.0
    for tk, (tg, tp) in s["trios"].items():
        if tg >= 2 and (tp / tg) < best_avg:
            best_avg = tp / tg
            best_trio = tk.split("|")
    out["champions"][k] = {
        "games": s["g"],
        "playRate": round(s["g"] / max(total_boards, 1) * 100, 1),
        "avgPlace": round(s["p"] / s["g"], 2),
        "top4": round(s["t4"] / s["g"] * 100, 1),
        "winrate": round(s["w"] / s["g"] * 100, 1),
        "stars": [round(x / s["g"] * 100, 1) for x in s["stars"]],
        "places": [round(x / s["g"] * 100, 1) for x in s["places"]],
        "itemCounts": [round(x / s["g"] * 100, 1) for x in s["icount"]],
        "bis": best_trio,
        "bisAvg": round(best_avg, 2) if best_trio else None
    }

for k, s in i_stats.items():
    if s["g"] >= 5:
        out["items"][k] = {"games": s["g"], "avgPlace": round(s["p"] / s["g"], 2), "top4": round(s["t4"] / s["g"] * 100, 1), "winrate": round(s["w"] / s["g"] * 100, 1)}

for k, s in c_stats.items():
    if s["g"] >= 4:
        out["comps"][k] = {"games": s["g"], "avgPlace": round(s["p"] / s["g"], 2), "top4": round(s["t4"] / s["g"] * 100, 1), "winrate": round(s["w"] / s["g"] * 100, 1)}

with open("stats.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, separators=(",", ":"))

print(f"✅ stats.json généré : {len(out['champions'])} champions, {len(out['items'])} objets, {len(out['comps'])} compos ({total_boards} plateaux)")
