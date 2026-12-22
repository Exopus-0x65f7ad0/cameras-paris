"""Met data/cameras.js à jour avec l'arrêté DUPA n° 2023-0727 du 18 juillet 2023.

Usage : python -I tools/merge_2023.py <sites.json> <crois.csv> data/cameras.js [sortie.js]

sites.json : tools/parse_arrete.py ; crois.csv : croisements de rues de Paris (nom1,nom2,lon,lat).
 - même numéro : la caméra garde sa position officielle ; sa catégorie suit l'annexe 2 ;
 - numéro remplacé (même lieu, l'ancien numéro a disparu de la liste) : on garde la position, on
   prend le nouveau numéro : ce n'est pas une caméra de plus ;
 - site nouveau : placé au croisement indiqué, ou à défaut à l'adresse (position approximative) ;
 - site absent de la liste de 2023, « abandonné » ou « retiré » : enlevé.
Les sites hors de Paris ne sont pas repris.
"""
import csv
import difflib
import json
import math
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request

ABBR = {"av": "avenue", "bd": "boulevard", "boul": "boulevard", "st": "saint", "ste": "sainte", "fbg": "faubourg", "gal": "general",
        "pl": "place", "1er": "ier", "i": "ier", "periph": "peripherique", "halles": "jardin", "nelson": "", "mandela": ""}
STOP = {"de", "du", "des", "la", "le", "les", "l", "d", "et", "en", "a", "au", "aux", "sur", "sous"}
TYPE = {"rue", "avenue", "boulevard", "place", "quai", "pont", "porte", "square", "passage", "impasse", "allee", "route", "port"}
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "geocode_cache.json")
# Lieux sans croisement exploitable, placés à la main sur le plan (position approximative).
MANUAL = {
    "07102": (48.858589, 2.296345),   # allée Jean Paulhan, avenue Gustave Eiffel
    "20090": (48.871462, 2.386023),   # passage Piat, rue Piat
    "13047": (48.827746, 2.376973),   # rue du Chevaleret, rue des Grands Moulins
    "19075": (48.878267, 2.372948),   # avenue Mathurin Moreau, rue des Chaufourniers
}
# Remplacements que la ressemblance des noms ne suffit pas à trouver : ancien numéro -> nouveau.
RENUM = {"49795": "17777", "47356": "17356", "32762": "14083", "69340": "08036"}
SAME_SPOT = {"97325T": "97325"}       # deux lignes distinctes dans l'annexe 1, au même endroit


def words(s):
    s = unicodedata.normalize("NFD", s.lower().replace("œ", "oe").replace("’", "'"))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return [w for w in (ABBR.get(w, w) for w in re.findall(r"[a-z0-9]+", s)) if w and w not in STOP]


def clean(n):
    n = re.sub(r"\s*[–—-]\s*Seine$", " — Seine", n.strip())
    n = re.sub(r"\s+[–-]\s*|\s*–\s*", " — ", n)
    n = re.sub(r"([a-zé])([A-Z][a-zé]+)", lambda m: m[1] + " " + m[2] if m[1] + m[2][0] not in ("cD", "cM") else m[0], n)
    n = n.replace("ruedu", "rue du").replace("Charlesde", "Charles de").replace("Pontau", "Pont au").replace("’", "'")
    return re.sub(r"\s+", " ", n)


def same(a, b):
    """Ressemblance de deux libellés, 0 à 1 (ordre des rues et abréviations ignorés)."""
    x, y = set(words(a)), set(words(b))
    cx, cy = x - TYPE, y - TYPE
    if not cx or not cy:
        return 0.0
    hit = sum(1 for w in cx if difflib.get_close_matches(w, cy, 1, 0.85))
    return hit / max(len(cx), len(cy))


def geocode(q, cp, cache):
    k = cp + "|" + q
    if k not in cache:
        url = "https://data.geopf.fr/geocodage/search?" + urllib.parse.urlencode({"q": q + " Paris", "postcode": cp, "limit": 1})
        f = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "paris-camera-map/1.0"}), timeout=20))["features"]
        ok = f and f[0]["properties"].get("score", 0) > 0.55
        cache[k] = [f[0]["geometry"]["coordinates"][1], f[0]["geometry"]["coordinates"][0]] if ok else None
    return cache[k]


def dist(a, b):
    return math.hypot((a[1] - b[1]) * 111320 * math.cos(math.radians(a[0])), (a[0] - b[0]) * 110574)


def main():
    sites_path, cross_path, cams_path = sys.argv[1:4]
    out_path = sys.argv[4] if len(sys.argv) > 4 else cams_path
    src = open(cams_path, encoding="utf-8").read()
    head, tail = src[:src.index("[")], src[src.rindex("]") + 1:]
    cams = json.loads(src[src.index("["):src.rindex("]") + 1])
    every = json.load(open(sites_path, encoding="utf-8"))
    outside = {s["id"].lstrip("0"): s for s in every if not re.match(r"75\d{3}$", s["cp"])}
    sites = [s for s in every if re.match(r"75\d{3}$", s["cp"])]
    dead = [s for s in sites if re.search(r"bandonn|etir", s["n"])]
    sites = [s for s in sites if s not in dead]
    cache = json.load(open(CACHE, encoding="utf-8")) if os.path.exists(CACHE) else {}
    norm = lambda i: str(i).lstrip("0")
    base = {norm(c["id"]): c for c in cams}
    kept, new = [], []
    for s in sites:
        c = base.pop(norm(s["id"]), None)
        if c is None:
            new.append(s)
            continue
        kept.append((c, s))
    # numéros remplacés : on apparie du plus ressemblant au moins ressemblant, un pour un
    pairs = sorted(((same(s["n"], c["n"]), s["cp"] == c["cp"], i, k) for i, s in enumerate(new) for k, c in base.items()
                    if abs(int(s["cp"]) - int(c["cp"] or 0)) <= 1 or same(s["n"], c["n"]) > 0.9), reverse=True, key=lambda t: t[:2])
    ren, ui, uk = [], set(), set()
    for a, b in RENUM.items():
        i = next((i for i, s in enumerate(new) if s["id"] == b), None)
        if a in base and i is not None:
            ui.add(i)
            uk.add(a)
            ren.append((base[a], new[i], 0.5))
    for k in [k for k in base if k in outside]:      # déjà dans la base, juste de l'autre côté de la limite
        kept.append((base.pop(k), outside[k]))
    for score, _, i, k in pairs:
        if score < 0.6 or i in ui or k in uk:
            continue
        ui.add(i)
        uk.add(k)
        ren.append((base[k], new[i], score))
    print("même numéro: %d | numéro remplacé: %d" % (len(kept), len(ren)))
    for c, s, q in ren:
        if q < 0.95:
            print("   remplacé %.2f : %s %s  ->  %s %s" % (q, c["id"], c["n"], s["id"], s["n"]))
    gone = [c for k, c in base.items() if k not in uk]
    print("enlevées (absentes de 2023):", [(c["id"], c["n"]) for c in gone] + [(s["id"], s["n"]) for s in dead])
    new = [s for i, s in enumerate(new) if i not in ui]

    cross = {}
    for r in csv.DictReader(open(cross_path, encoding="utf-8")):
        try:
            cross.setdefault(frozenset((" ".join(words(r["nom1"])), " ".join(words(r["nom2"])))), []).append((float(r["lat"]), float(r["lon"])))
        except ValueError:
            pass
    streets = sorted({n for k in cross for n in k})

    def street(t):
        t = " ".join(words(re.sub(r"\(.*?\)|^\d+[-\d]*,", "", t)))
        m = difflib.get_close_matches(t, streets, 1, 0.9) if t else []
        return m[0] if m else None

    old, add, miss = {}, [], []
    for c, s in kept + [(c, s) for c, s, _ in ren]:
        old[id(c)] = c["c"]
        c["id"], c["c"], c["y23"] = s["id"], "vv" if s["a2"] else "pvpp", 1
        if c["n"].startswith("#N/A"):
            c["n"] = clean(s["n"])
    how = {"croisement": 0, "adresse": 0, "main": 0}
    for s in new:
        n = clean(s["n"])
        parts = [p.strip() for p in re.split(r",|—", re.sub(r"\(.*?\)", "", n)) if p.strip() and p.strip() != "Seine"]
        st = [q for q in (street(p) for p in parts) if q]
        p, mode = MANUAL.get(s["id"]), "main"
        if s["id"] in SAME_SPOT:
            p = next((c["la"], c["lo"]) for c in cams if c["id"] == SAME_SPOT[s["id"]])
        if p is None:
            for a in range(len(st)):
                for b in range(a + 1, len(st)):
                    hits = cross.get(frozenset((st[a], st[b])))
                    if hits and p is None:
                        p, mode = (sum(h[0] for h in hits) / len(hits), sum(h[1] for h in hits) / len(hits)), "croisement"
                        if max(dist(p, h) for h in hits) > 60:      # deux croisements éloignés : le premier
                            p = hits[0]
        if p is None:
            for q in ([re.sub(r"^(\d+)-\d+", r"\1", n)] if re.match(r"\d", n) else []) + parts:
                p, mode = geocode(q, s["cp"], cache), "adresse"
                if p:
                    break
        if not p:
            miss.append((s["id"], s["cp"], n))
            continue
        how[mode] += 1
        add.append({"la": round(p[0], 6), "lo": round(p[1], 6), "c": "vv" if s["a2"] else "pvpp", "ap": 1, "n": n, "id": s["id"],
                    "cp": s["cp"], "d": "", "s": "ar", "y23": 1, "_m": mode})
    print("nouveaux sites: %d | placés:" % len(new), how, "| non placés:", miss)
    print("placés à l'adresse seulement:", [(a["id"], a["n"], a["la"], a["lo"]) for a in add if a["_m"] == "adresse"])
    for a in add:
        a.pop("_m")
    out = [c for c in cams if id(c) in old] + add
    for c in out:
        c.pop("y23", None)
    print("total: %d (avant %d) | verbalisation: %d | police seule: %d | passées en verbalisation: %d | n'y sont plus: %d" % (
        len(out), len(cams), sum(c["c"] == "vv" for c in out), sum(c["c"] != "vv" for c in out),
        sum(v != "vv" and c["c"] == "vv" for c in cams for v in [old.get(id(c), c["c"])]),
        sum(v == "vv" and c["c"] != "vv" for c in cams for v in [old.get(id(c), c["c"])])))
    json.dump(cache, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=0, sort_keys=True)
    open(out_path, "w", encoding="utf-8").write(head + json.dumps(out, ensure_ascii=False, separators=(",", ":")) + tail)


if __name__ == "__main__":
    main()
