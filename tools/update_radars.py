"""Met data/radars.json à jour depuis la liste officielle des radars (ministère de l'Intérieur, data.gouv.fr).

Usage : python tools/update_radars.py            (bibliothèque standard seulement)

Lancé chaque jour par .github/workflows/radars.yml. Route et commune viennent du géocodage inverse
de la Géoplateforme (IGN) ; elles ne sont demandées que pour les radars nouveaux ou déplacés.
Rien n'est écrit si la liste est vide, illisible ou anormalement courte.
"""
import csv
import io
import json
import math
import os
import sys
import urllib.parse
import urllib.request
import uuid

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "radars.json")
DATASET = "https://www.data.gouv.fr/api/1/datasets/liste-des-radars-fixes-en-france/"
REVERSE = "https://data.geopf.fr/geocodage/reverse/csv"
UA = {"User-Agent": "paris-camera-map/1.0"}
TYPES = {"ETF", "ETD", "ETT", "ETFR", "ETPN", "ETVM", "ETU"}
FAR = 150.0          # m : au-delà, l'adresse la plus proche ne décrit plus l'endroit
# métropole, Antilles, Guyane, Réunion, Mayotte (sud, nord, ouest, est)
BOXES = [(41.2, 51.2, -5.3, 9.7), (14.3, 18.2, -63.2, -60.7), (2.0, 6.0, -54.7, -51.5), (-21.5, -20.7, 55.1, 56.0), (-13.1, -12.5, 44.9, 45.4)]


def get(url, data=None, headers=None, timeout=120):
    return urllib.request.urlopen(urllib.request.Request(url, data=data, headers={**UA, **(headers or {})}), timeout=timeout).read()


def decode(raw):
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


def latest():
    res = [r for r in json.loads(get(DATASET))["resources"] if (r.get("format") or "").lower() == "csv"]
    if not res:
        sys.exit("aucun fichier CSV dans le jeu de données officiel")
    r = max(res, key=lambda r: r["last_modified"])
    host = urllib.parse.urlparse(r["url"])
    if host.scheme != "https" or not host.hostname.endswith("data.gouv.fr"):
        sys.exit("adresse inattendue : " + r["url"])
    return r["url"], r["last_modified"][:10]


def parse(text):
    out, bad, seen = [], [], set()
    for row in csv.DictReader(io.StringIO(text), delimiter=";"):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items() if isinstance(v, str)}
        try:
            la, lo = (float(row[k].replace(",", ".")) for k in ("latitude", "longitude"))
        except (KeyError, ValueError):
            bad.append(row)
            continue
        num, t, v = row.get("numéro de radar", ""), row.get("type de radar", ""), row.get("vma", "")
        if not any(s <= la <= n and w <= lo <= e for s, n, w, e in BOXES) or t not in TYPES:
            bad.append(row)
            continue
        if (num, la, lo) in seen:
            continue
        seen.add((num, la, lo))
        r = {"i": num, "t": t, "la": round(la, 6), "lo": round(lo, 6), "d": row.get("date de mise en service", "")[:10]}
        if v.isdigit():
            r["v"] = int(v)
        out.append(r)
    return out, bad


def reverse(points):
    """Adresse la plus proche de chaque point (lat, lon), par lots : {rang: (distance, rue, commune)}."""
    out = {}
    for k in range(0, len(points), 3000):
        body = "k,lat,lon\n" + "".join(f"{k + j},{la:.6f},{lo:.6f}\n" for j, (la, lo) in enumerate(points[k:k + 3000]))
        b = uuid.uuid4().hex
        form = (f'--{b}\r\nContent-Disposition: form-data; name="data"; filename="r.csv"\r\nContent-Type: text/csv\r\n\r\n{body}\r\n--{b}--\r\n').encode()
        for x in csv.DictReader(io.StringIO(get(REVERSE, form, {"Content-Type": "multipart/form-data; boundary=" + b}).decode("utf-8"))):
            if x.get("result_distance") and x.get("result_city"):
                out[int(x["k"])] = float(x["result_distance"]), x.get("result_street") or "", x["result_city"]
    return out


def places(radars):
    """Ajoute n (rue ou route la plus proche, à moins de FAR) et c (commune, ou la plus proche)."""
    for j, (d, street, town) in reverse([(r["la"], r["lo"]) for r in radars]).items():
        radars[j]["c"] = town
        if street and d <= FAR:
            radars[j]["n"] = street[:1].upper() + street[1:]
    # en pleine campagne : on cherche une adresse 500 m puis 1 500 m plus loin, dans huit directions
    for step in (500, 1500):
        lost = [r for r in radars if "c" not in r]
        around = [(r["la"] + step * math.cos(a) / 110574, r["lo"] + step * math.sin(a) / (111320 * math.cos(math.radians(r["la"]))))
                  for r in lost for a in (i * math.pi / 4 for i in range(8))]
        best = {}
        for j, (d, _, town) in reverse(around).items():
            if d < best.get(j // 8, (1e9,))[0]:
                best[j // 8] = d, town
        for j, (_, town) in best.items():
            lost[j]["c"] = town


def main():
    old = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {"r": []}
    url, date = latest()
    if url == old.get("url"):
        print("déjà à jour :", date, len(old["r"]), "radars")
        return
    radars, bad = parse(decode(get(url)))
    print("liste du", date, ":", len(radars), "radars |", len(bad), "lignes écartées", bad[:5])
    if len(radars) < 1000 or len(radars) < 0.7 * len(old["r"]):
        sys.exit("liste anormalement courte : ancienne version conservée")
    known = {(r["i"], r["la"], r["lo"]): r for r in old["r"]}
    todo = []
    for r in radars:
        k = known.get((r["i"], r["la"], r["lo"]))
        if k:
            r.update({x: k[x] for x in ("n", "c") if x in k})
        else:
            todo.append(r)
    places(todo)
    print("adresses demandées :", len(todo), "| avec commune :", sum("c" in r for r in radars), "| avec rue :", sum("n" in r for r in radars))
    with open(OUT + ".tmp", "w", encoding="utf-8", newline="\n") as f:
        json.dump({"date": date, "url": url, "r": radars}, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(OUT + ".tmp", OUT)


if __name__ == "__main__":
    main()
