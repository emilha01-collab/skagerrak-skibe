"""Samler skibenes ruter i Skagerrak fra Open Waters AIS. Koeres af GitHub hver 4. time.

1. Find skibe, der har vaeret i det store omraade siden sidst (et enkelt opslag).
2. Spring dem over, der har ligget stille siden sidst.
3. Hent ruten for resten og gem punkterne i Skagerrak i data/<dag>.json.
"""
import datetime as D, json, math, os, sys, time, urllib.error, urllib.parse, urllib.request

KILDE = os.environ.get("AIS_KILDE", "https://ais.openwaters.io")
PROJEKT = os.environ.get("PROJEKT", "")                      # projektets webadresse, saa kilden kan se, hvem der spoerger
AGENT = f"skagerrak-log/1.0 ({PROJEKT})" if PROJEKT else "ship-view-prototype/0.1"
OMRAADE = (55.5, 5.0, 60.0, 13.0)                            # her ledes der efter skibe (syd, vest, nord, oest)
GEM = (56.9, 8.0, 58.5, 11.0)                                # punkter herfra gemmes
MIDT = (57.7, 9.5)
TYPER = set(range(60, 90)) | {30, 31, 32, 33, 34, 35, 36} | set(range(50, 60))
PAUSE = float(os.environ.get("PAUSE", "5.5"))                # kilden tillader 12 ruter i minuttet
HOEJST = int(os.environ.get("HOEJST", "300"))
HER = os.path.dirname(os.path.abspath(__file__)); DATA = os.path.join(HER, "data")


def hent(sti):
    for forsoeg in range(4):
        try:
            r = urllib.request.Request(KILDE + sti, headers={"User-Agent": AGENT})
            with urllib.request.urlopen(r, timeout=60) as s:
                return json.load(s)
        except urllib.error.HTTPError as e:
            if e.code == 404: return None
            if e.code not in (429, 500, 502, 503, 504) or forsoeg == 3: raise
        except (urllib.error.URLError, TimeoutError):
            if forsoeg == 3: raise
        time.sleep(30 * (forsoeg + 1))


def km(a, b):
    x = math.radians(b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2)); y = math.radians(b[0] - a[0])
    return 6371 * math.hypot(x, y)


def opslag(boks, typer, sek, dybde=0):
    """Alle skibe i boksen. Kilden skaerer lange svar af (truncated) og udelader de aeldste, saa deles boksen i fire."""
    svar = hent(f"/v1/vessels?bbox={','.join(map(str, boks))}&type={typer}&max_age={sek}&max_age_moving={sek}") or {}
    if not svar.get("truncated"): return svar.get("features") or []
    if dybde == 5: print("Svaret er stadig skaaret af:", typer); return svar.get("features") or []
    s, v, n, o = boks; ms, mv = (s + n) / 2, (v + o) / 2; ud = []
    for b in ((s, v, ms, mv), (s, mv, ms, o), (ms, v, n, mv), (ms, mv, n, o)):
        time.sleep(min(1, PAUSE)); ud += opslag(b, typer, sek, dybde + 1)
    return ud


def udvaelg(skibe, foer, timer):
    """skibe: {mmsi: (lat, lon, fart, type)}. foer: {mmsi: [lat, lon]} fra sidste koersel. Giver dem, hvis rute skal hentes."""
    ud = []
    for m, (lat, lon, fart, typ) in skibe.items():
        if typ not in TYPER: continue
        d = km(MIDT, (lat, lon))
        if d > 110 + timer * 45: continue                    # kan ikke have naaet hertil siden sidst
        gl = foer.get(str(m))
        if gl and (fart or 0) < 1 and km(gl, (lat, lon)) < 2: continue
        ud.append((0 if 60 <= typ <= 89 or typ in (35, 55) else 1, d, m))
    return [m for _, _, m in sorted(ud)]


def laes(navn, ellers):
    try:
        with open(os.path.join(DATA, navn), encoding="utf-8") as f: return json.load(f)
    except (OSError, ValueError): return ellers


def skriv(navn, x):
    sti = os.path.join(DATA, navn)
    with open(sti + ".ny", "w", encoding="utf-8", newline="\n") as f: json.dump(x, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(sti + ".ny", sti)


def main():
    os.makedirs(DATA, exist_ok=True)
    nu = int(time.time() // 60); stand = laes("stand.json", {"til": nu - 1440, "sted": {}}); oversigt = laes("oversigt.json", {"dage": {}})
    fra = max(stand["til"], nu - 7 * 1440); timer = (nu - fra) / 60 + 1; sek = int(timer * 3600)
    alle = {}
    for f in opslag(OMRAADE, "60-89", sek) + opslag(OMRAADE, "30-59", sek):
        g, p = f.get("geometry"), f["properties"]
        if g: alle[p["mmsi"]] = (g["coordinates"][1], g["coordinates"][0], p.get("sog"), p.get("type") or 0, p)
    valgt = udvaelg({m: v[:4] for m, v in alle.items()}, stand["sted"], timer)
    print(f"{len(alle)} skibe i omraadet, {len(valgt)} ruter skal hentes, {timer:.1f} timer tilbage")
    if len(valgt) > HOEJST: print(f"Tager kun de {HOEJST} vigtigste")
    iso = lambda m: urllib.parse.quote(D.datetime.fromtimestamp(m * 60, D.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    ud, fejl = [], 0
    for m in valgt[:HOEJST]:
        try: t = hent(f"/v1/vessels/{m}/track?from={iso(fra - 60)}&to={iso(nu)}&interval=10m")
        except Exception as e: print("fejl", m, e); fejl += 1; t = None
        time.sleep(PAUSE)
        if fejl > 15: sys.exit("Kilden svarer ikke. Proever igen naeste gang fra samme sted.")
        g = (t or {}).get("geometry") or {}; q = (t or {}).get("properties") or {}
        xy = g.get("coordinates") or []; xy = [xy] if g.get("type") == "Point" else xy
        tid, sog, cog = (q.get(k) or [] for k in ("times", "sog", "cog")); pkt = []
        for i, (lon, lat, *_) in enumerate(xy):
            if GEM[0] <= lat <= GEM[2] and GEM[1] <= lon <= GEM[3] and i < len(tid):
                mi = int(D.datetime.fromisoformat(tid[i].replace("Z", "+00:00")).timestamp() // 60)
                pkt.append([mi, round(lat, 4), round(lon, 4), sog[i] if i < len(sog) else None, cog[i] if i < len(cog) else None])
        if not pkt: continue
        p = alle[m][4]; s = {k: p[k] for k in ("mmsi", "name", "imo", "type", "length", "beam", "callsign", "destination", "eta", "draught") if p.get(k)}
        s["p"] = pkt; ud.append(s)
    dag = D.datetime.fromtimestamp(nu * 60, D.timezone.utc).strftime("%Y-%m-%d"); d = laes(dag + ".json", {"koersler": []})
    d["kilde"] = "Open Waters AIS (https://openwaters.io/ais/). Contains data under the Norwegian licence for Open Government data (NLOD) distributed by the Norwegian Coastal Administration."
    d["koersler"].append({"fra": fra, "til": nu, "skibe": ud}); skriv(dag + ".json", d)
    oversigt["dage"][dag] = [min(k["fra"] for k in d["koersler"]), nu]; skriv("oversigt.json", oversigt)
    skriv("stand.json", {"til": nu, "sted": {str(m): [round(v[0], 3), round(v[1], 3)] for m, v in alle.items() if v[3] in TYPER}})
    print(f"Gemte {len(ud)} skibe med {sum(len(s['p']) for s in ud)} punkter. Fejl: {fejl}")


if __name__ == "__main__": main()