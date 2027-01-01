"""Fylder op med Soefartsstyrelsens gratis skibsdata, som kommer ca. tre doegn senere. Koeres af GitHub sammen med hent.py.

1. Se, hvilke dage der ligger klar, og som ikke er hentet foer.
2. Laes dagens store fil (ca. 500 MB) loebende uden at gemme den.
3. Gem kun de stoerre skibes ruter i Skagerrak i data/dansk/<dag>.json.
"""
import csv, datetime as D, json, math, os, re, struct, sys, time, urllib.request, zlib

KILDE = os.environ.get("DANSK_KILDE", "https://s3.eu-central-1.amazonaws.com/aisdata.ais.dk")
PROJEKT = os.environ.get("PROJEKT", ""); AGENT = f"skagerrak-log/1.0 ({PROJEKT})" if PROJEKT else "ship-view-prototype/0.1"
GEM = (56.9, 8.0, 58.5, 11.0)                                # samme omraade som i hent.py (syd, vest, nord, oest)
START = os.environ.get("START", "2026-12-29")
DAGE = int(os.environ.get("DAGE", "3"))                      # hoejst saa mange dage pr. koersel
DATA = os.environ.get("DATA") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
TYPER = {"fishing": 30, "towing": 31, "towing long/wide": 32, "dredging": 33, "diving": 34, "military": 35, "hsc": 40, "pilot": 50, "sar": 51, "tug": 52,
         "port tender": 53, "anti-pollution": 54, "law enforcement": 55, "medical": 58, "passenger": 60, "cargo": 70, "tanker": 80}   # lystbaade gemmes ikke


def hent(url): return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=90)


def klar():
    """De dage, der ligger hos Soefartsstyrelsen."""
    ud, nu, d = set(), D.datetime.now(D.timezone.utc).date(), D.date.fromisoformat(START)
    d = max(d, nu - D.timedelta(days=45)).replace(day=1)
    while d <= nu:
        with hent(f"{KILDE}?prefix=aisdk-{d:%Y-%m}") as s: ud |= set(re.findall(r"<Key>aisdk-(\d{4}-\d\d-\d\d)\.zip</Key>", s.read().decode()))
        d = (d + D.timedelta(days=32)).replace(day=1)
    return sorted(x for x in ud if x >= START)


def linjer(dag):
    """Linjerne i dagens fil, pakket ud undervejs. Stopper med en fejl, hvis filen ikke kom helt med."""
    with hent(f"{KILDE}/aisdk-{dag}.zip") as r:
        h = r.read(30)
        if h[:4] != b"PK\x03\x04" or struct.unpack("<H", h[8:10])[0] != 8: raise ValueError("ukendt filformat")
        r.read(sum(struct.unpack("<HH", h[26:30]))); z = zlib.decompressobj(-15); rest = b""
        while not z.eof:
            b = r.read(1 << 20)
            if not b: raise ValueError("filen blev afbrudt")
            dele = (rest + z.decompress(b)).split(b"\n"); rest = dele.pop(); yield from dele
        if rest: yield rest


def tal(x):
    try: return float(x)
    except ValueError: return None


def eta(x):                                                  # samme form som i hent.py: 01-16 19:00
    m = re.match(r"(\d\d)/(\d\d)/\d{4} (\d\d:\d\d)", x); return f"{m[2]}-{m[1]} {m[3]}" if m else None


def knob(a, b):
    x = math.radians(b[2] - a[2]) * math.cos(math.radians(57.7)); y = math.radians(b[1] - a[1])
    return 6371 / 1.852 * math.hypot(x, y) / max(abs(b[0] - a[0]), 1) * 60


def rens(p):
    """Fjerner enkelte vilde positioner og det meste af den tid, skibet ligger stille."""
    p = [x for i, x in enumerate(p) if not (n := [q for q in (p[i - 1] if i else None, p[i + 1] if i + 1 < len(p) else None) if q]) or any(knob(x, q) < 60 for q in n)]
    ud = []
    for x in p:
        if ud and (x[3] or 0) < .5 and (ud[-1][3] or 0) < .5 and x[0] - ud[-1][0] < 25: continue
        ud.append(x)
    return ud


def laes_dag(dag):
    start = int(D.datetime.fromisoformat(dag + "T00:00:00+00:00").timestamp() // 60); dansk = dag[8:] + "/" + dag[5:7] + "/" + dag[:4]
    skibe, antal, i, minut = {}, 0, None, {}
    for l in linjer(dag):
        antal += 1
        if i is None:
            i = {n.strip(): k for k, n in enumerate(l.decode("utf-8-sig").lstrip("# ").split(","))}
            T, K, M, LA, LO = (i[n] for n in ("Timestamp", "Type of mobile", "MMSI", "Latitude", "Longitude")); continue
        p = l.split(b",", LO + 1)
        if len(p) < LO + 2 or p[LA][:3] not in (b"56.", b"57.", b"58.") or p[K] != b"Class A": continue
        la, lo = tal(p[LA]), tal(p[LO])
        if la is None or lo is None or not (GEM[0] <= la <= GEM[2] and GEM[1] <= lo <= GEM[3]): continue
        t = p[T].decode()
        if t[:10] != dansk: continue
        m = start + int(t[11:13]) * 60 + int(t[14:16]); s = skibe.get(p[M])
        if s is None: s = skibe[p[M]] = {"p": {}, "x": {}}
        ny = m // 10 not in s["p"]
        if not ny and m % 10 != 5: continue                  # et punkt hvert 10. minut er nok; lidt ekstra linjer fanger navn og maal
        q = next(csv.reader([l.decode("utf-8", "replace").strip()])); f = lambda n: q[i[n]].strip() if n in i and i[n] < len(q) else ""
        if ny: s["p"][m // 10] = [m, round(la, 4), round(lo, 4), tal(f("SOG")), tal(f("COG"))]
        for n in ("Name", "IMO", "Callsign", "Ship type", "Length", "Width", "Draught", "Destination", "ETA"):
            v = f(n)
            if v and v not in ("Unknown", "Undefined"): s["x"][n] = v
    if antal < int(os.environ.get("MINDST", "1000000")): raise ValueError(f"kun {antal} linjer")
    ud = []
    for mmsi, s in skibe.items():
        x, p = s["x"], rens([s["p"][k] for k in sorted(s["p"])]); hel = lambda n: int(tal(x.get(n, "")) or 0)
        typ = TYPER.get(x.get("Ship type", "").lower(), 0)
        if not mmsi.isdigit() or not 2e8 <= int(mmsi) < 8e8 or len(p) < 2 or max(q[3] or 0 for q in p) < 1: continue
        if not typ and (x.get("Ship type", "").lower() in ("sailing", "pleasure") or hel("Length") < 50 or not hel("IMO")): continue
        r = {"mmsi": int(mmsi), "name": x.get("Name"), "imo": hel("IMO"), "type": typ, "length": hel("Length"), "beam": hel("Width"), "callsign": x.get("Callsign"),
             "destination": x.get("Destination"), "eta": eta(x.get("ETA", "")), "draught": tal(x.get("Draught", "")), "p": p}
        ud.append({k: v for k, v in r.items() if v})
    return {"kilde": "Soefartsstyrelsen (Danish Maritime Authority), http://aisdata.ais.dk. Bearbejdet: kun udvalgte skibe og punkter.",
            "koersler": [{"fra": start, "til": start + 1440, "skibe": sorted(ud, key=lambda s: s["mmsi"])}]}, antal


def skriv(navn, x):
    sti = os.path.join(DATA, navn); os.makedirs(os.path.dirname(sti), exist_ok=True)
    with open(sti + ".ny", "w", encoding="utf-8", newline="\n") as f: json.dump(x, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(sti + ".ny", sti)


def main():
    try:
        with open(os.path.join(DATA, "dansk.json"), encoding="utf-8") as f: oversigt = json.load(f)
    except FileNotFoundError: oversigt = {"dage": {}}
    mangler = [d for d in klar() if d not in oversigt["dage"]]; fejl = 0
    print("Nye dage:", ", ".join(mangler) or "ingen")
    for dag in mangler[:DAGE]:
        t0 = time.time()
        for forsoeg in range(3):
            try: d, antal = laes_dag(dag); break
            except (OSError, ValueError, zlib.error) as e: print("fejl", dag, e, flush=True); d = None; time.sleep(float(os.environ.get("PAUSE", "30")))
        if d is None: fejl += 1; continue
        k = d["koersler"][0]; skriv(f"dansk/{dag}.json", d); oversigt["dage"][dag] = [k["fra"], k["til"]]; skriv("dansk.json", oversigt)
        print(f"{dag}: {antal} linjer, {len(k['skibe'])} skibe, {sum(len(s['p']) for s in k['skibe'])} punkter, {time.time() - t0:.0f} s", flush=True)
    if fejl: sys.exit("Nogle dage kunne ikke hentes. De proeves igen naeste gang.")


if __name__ == "__main__": main()
