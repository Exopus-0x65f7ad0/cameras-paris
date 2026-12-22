"""Construit data/cameras.js à partir des sources ouvertes.

Usage : python build_data.py <dossier_pvpp> <osm.json> <sortie.js>

<dossier_pvpp> doit contenir :
  pvpp.kml     KML officiel Préfecture de police (data.gouv.fr, 2018)
  annexe1.csv  Liste PVPP du BO Ville de Paris du 01/02/2019
  data.csv     Emplacements de l'annexe déjà géolocalisés
  crois.csv    Croisements de rues de Paris (nom1,nom2,lon,lat)
<osm.json> : export Overpass (man_made=surveillance, speed_camera, enforcement)
"""
import csv
import html
import json
import math
import os
import re
import sys
import unicodedata

src, osm_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]


def norm(s):
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\b(de|du|des|la|le|les|l|d)\b", " ", s).split()


def key(s):
    return " ".join(norm(s))


def dist(a, b):
    dx = (a[1] - b[1]) * 73500
    dy = (a[0] - b[0]) * 111200
    return math.hypot(dx, dy)


def in_paris(lat, lon):
    return 48.80 < lat < 48.91 and 2.22 < lon < 2.48


cams = []

# ---------- 1. PVPP officiel (KML Préfecture de police) ----------
kml = open(os.path.join(src, "pvpp.kml"), encoding="utf-8", errors="replace").read()
annexe = {}
for r in csv.reader(open(os.path.join(src, "annexe1.csv"), encoding="utf-8"), delimiter=";"):
    if r and r[0].isdigit():
        annexe[r[1].strip().lstrip("0")] = r

# Annexe 2 : caméras du PVPP visibles par les agents habilités de la Ville de Paris
# (ce sont celles que la Ville utilise pour la vidéo-verbalisation).
annexe2 = {}
for r in csv.reader(open(os.path.join(src, "annexe2.csv"), encoding="utf-8"), delimiter=";"):
    if r and r[0].isdigit():
        annexe2[r[1].strip().lstrip("0")] = r
for num, r in annexe2.items():
    annexe.setdefault(num, r)

pvpp_nums = set()
for pm in re.findall(r"<Placemark>(.*?)</Placemark>", kml, re.S):
    d = {k.strip(): html.unescape(v).strip() for k, v in re.findall(r'<Data name="([^"]+)">\s*<value>(.*?)</value>', pm, re.S)}
    m = re.search(r"<coordinates>\s*([-\d.]+),([-\d.]+)", pm)
    if not m:
        continue
    lon, lat = float(m.group(1)), float(m.group(2))
    if not in_paris(lat, lon):
        continue
    vals = list(d.values())
    name, num, cp, date = (vals + [""] * 4)[:4]
    a = annexe.get(num.lstrip("0"))
    if a:
        name = a[2].strip()
    pvpp_nums.add(num.lstrip("0"))
    cams.append({"la": lat, "lo": lon, "c": "vv" if num.lstrip("0") in annexe2 else "pvpp", "n": name, "id": num, "cp": cp, "d": date,
                 "o": "Préfecture de police de Paris", "s": "pp"})
n_kml = len(cams)

# ---------- 2. Compléments BO 2019 (annexe 1) ----------
geo = {}
for r in csv.DictReader(open(os.path.join(src, "data.csv"), encoding="utf-8"), delimiter=";"):
    try:
        geo[r["Numéro"].strip().lstrip("0")] = (float(r["lat"]), float(r["lon"]))
    except (ValueError, KeyError):
        pass

cross = {}
for r in csv.DictReader(open(os.path.join(src, "crois.csv"), encoding="utf-8")):
    try:
        p = (float(r["lat"]), float(r["lon"]))
    except ValueError:
        continue
    a, b = key(r["nom1"]), key(r["nom2"])
    cross[(a, b)] = p
    cross[(b, a)] = p

CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "geocode_cache.json")
cache = json.load(open(CACHE, encoding="utf-8")) if os.path.exists(CACHE) else {}


def geocode(text, postcode):
    """Géocodage de secours (Géoplateforme IGN / BAN), résultats mis en cache."""
    import urllib.parse
    import urllib.request
    k = postcode + "|" + text
    if k not in cache:
        url = "https://data.geopf.fr/geocodage/search?" + urllib.parse.urlencode(
            {"q": text + " Paris", "postcode": postcode, "limit": 1})
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "paris-camera-map/1.0"})
            f = json.load(urllib.request.urlopen(req, timeout=20))["features"]
            ok = f and f[0]["properties"].get("score", 0) > 0.45
            cache[k] = [f[0]["geometry"]["coordinates"][1], f[0]["geometry"]["coordinates"][0]] if ok else None
        except Exception as e:  # réseau indisponible : on n'écrit pas d'échec dans le cache
            print("géocodage impossible:", text, e)
            return None
    return tuple(cache[k]) if cache[k] else None


# Lieux décrits sans rue ni croisement : placés à la main (position approximative).
MANUAL = {  # positions vérifiées sur OpenStreetMap / Base Adresse Nationale
    "12088": (48.83217, 2.39933),  # stade Léo Lagrange, 68 boulevard Poniatowski
    "13101": (48.83465, 2.37696),  # passerelle Simone de Beauvoir, rive gauche
    "13102": (48.8432, 2.3668),  # viaduc d'Austerlitz, rive gauche
    "13091": (48.8178, 2.3587),  # rue Paul Bourget
    "16152": (48.85412, 2.2263),  # passerelle de l'Avre
    "18113": (48.8957, 2.3576),  # Chapelle International, rue Mado Maurin
    "18114": (48.8966, 2.3572),  # Chapelle International, rue des Cheminots
}

n_add = n_miss = 0
for num, r in annexe.items():
    if num in pvpp_nums:
        continue
    p = geo.get(num)
    approx = False
    if not p:
        parts = [key(x) for x in r[3:6] if x.strip()] or [key(x) for x in r[2].split(",")]
        for i in range(len(parts)):
            for j in range(len(parts)):
                if i != j and (parts[i], parts[j]) in cross:
                    p = cross[(parts[i], parts[j])]
        approx = True
    if not p:
        raw = [x.strip() for x in r[2].replace("—", ",").replace("/", ",").split(",") if len(x.strip()) > 3]
        for q in [r[2]] + raw:
            q = re.sub(r"\(.*?\)", "", q).strip()
            p = geocode(q, r[0])
            if p:
                break
    if not p:
        p = MANUAL.get(num)
    if not p or not in_paris(*p):
        print("non localisé:", r[0], r[1], r[2])
        n_miss += 1
        continue
    n_add += 1
    date = r[7].strip() if len(r) > 7 else ""
    cams.append({"la": p[0], "lo": p[1], "c": "vv" if num in annexe2 else "pvpp", "ap": 1 if approx else "",
                 "n": r[2].strip(), "id": r[1].strip(), "cp": r[0],
                 "d": "" if date.lower().startswith("inconnu") else date,
                 "o": "Préfecture de police de Paris", "s": "bo"})

json.dump(cache, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=0, sort_keys=True)

# ---------- 3. OpenStreetMap ----------
official = [(c["la"], c["lo"]) for c in cams]
grid = {}
for p in official:
    grid.setdefault((int(p[0] * 2000), int(p[1] * 2000)), []).append(p)


def near_official(p, r=15):
    gx, gy = int(p[0] * 2000), int(p[1] * 2000)
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            for q in grid.get((gx + i, gy + j), ()):
                if dist(p, q) < r:
                    return True
    return False


POLICE = re.compile(r"pr[ée]fecture|police|minist[èe]re de l.int[ée]rieur|pvpp", re.I)
TRANSPORT = re.compile(r"ratp|sncf|transilien|gares? ?(&|et) ?connexions|keolis|transdev", re.I)
VILLE = re.compile(r"mairie|ville de paris", re.I)

n_osm = n_dup = n_skip = 0
# dates de dernière modification des fiches OSM (fichier meta.json à côté de l'export)
META = {}
_mp = os.path.join(os.path.dirname(osm_path), "meta.json")
if os.path.exists(_mp):
    for _e in json.load(open(_mp, encoding="utf-8"))["elements"]:
        META[(_e["type"], _e["id"])] = _e.get("timestamp", "")
route_pts = []
osm_cams = []
n_official = len(cams)
for e in json.load(open(osm_path, encoding="utf-8"))["elements"]:
    t = e.get("tags", {})
    lat = e.get("lat") or e.get("center", {}).get("lat")
    lon = e.get("lon") or e.get("center", {}).get("lon")
    if lat is None or not in_paris(lat, lon):
        continue
    # objets qui ne sont pas (ou plus) des caméras
    if any(k.startswith(("disused:", "abandoned:", "removed:", "was:", "proposed:", "razed:")) for k in t) \
            or t.get("surveillance:type") == "guard" or "to be deleted" in t.get("fixme", ""):
        n_skip += 1
        continue
    op = t.get("operator", "").strip()
    zone = t.get("surveillance:zone", "")
    stype = t.get("surveillance:type", "")
    surv = t.get("surveillance", "")
    enf = t.get("enforcement", "")
    kind = ""
    if t.get("highway") == "speed_camera" or enf:
        cat = "route"
        kind = {"maxspeed": "Radar de vitesse", "traffic_signals": "Radar de feu rouge",
                "access": "Contrôle d'accès / voie réservée", "mindistance": "Radar de distance"}.get(enf, "Radar automatique")
    elif stype == "ALPR":
        cat, kind = "route", "Lecture automatique de plaques (LAPI)"
    elif POLICE.search(op):
        cat = "pvpp"
    elif zone == "traffic":
        cat, kind = "route", "Caméra de circulation"
    elif TRANSPORT.search(op) or "station" in zone or "platform" in zone:
        cat = "transport"
    elif surv == "public" or VILLE.search(op):
        cat = "public"
    else:
        cat = "prive"
    p = (lat, lon)
    if cat == "route":
        if any(dist(p, q) < 12 for q in route_pts):
            n_dup += 1
            continue
        route_pts.append(p)
    c = {"la": round(lat, 6), "lo": round(lon, 6), "c": cat, "s": "osm"}
    if op:
        c["o"] = op
    if kind:
        c["k"] = kind
    if zone:
        c["z"] = zone
    ct = t.get("camera:type", "")
    if ct:
        c["t"] = ct
    if t.get("maxspeed"):
        c["v"] = t["maxspeed"]
    di = (t.get("camera:direction") or t.get("direction") or "").strip().upper()
    CARD = {"N": 0, "NNE": 22, "NE": 45, "ENE": 67, "E": 90, "ESE": 112, "SE": 135, "SSE": 157, "S": 180,
            "SSW": 202, "SW": 225, "WSW": 247, "W": 270, "WNW": 292, "NW": 315, "NNW": 337}
    if re.fullmatch(r"-?\d+(\.\d+)?", di):
        c["di"] = int(float(di)) % 360
    elif di in CARD:
        c["di"] = CARD[di]
    nm = t.get("name") or t.get("description") or ""
    if nm:
        c["n"] = nm[:140]
    if e["type"] == "node":
        c["id"] = str(e["id"])
    # relevé ancien importé de sous-surveillance.net, jamais revérifié sur place
    seen = (t.get("check_date") or t.get("survey:date") or "")[:4]
    if seen.isdigit():
        c["y"] = seen
    # Fiabilité : « à confirmer » si le relevé est signalé douteux, s'il date d'avant 2021,
    # ou s'il n'a aucune date et que la fiche n'a pas été touchée depuis 2021.
    edited = META.get((e["type"], e["id"]), "")[:4]
    fx = t.get("fixme", "").lower()
    if "plus pr" in fx or "not sure" in fx or "pas s" in fx \
            or (seen.isdigit() and seen < "2021") \
            or (not seen.isdigit() and edited and edited < "2021"):
        c["u"] = 1
    if surv == "indoor":
        c["in"] = 1
    osm_cams.append(c)

# --- 3a. une même caméra présente dans la liste officielle ET dans OSM ---
# OSM contient une copie des caméras du PVPP (souvent sans opérateur). On apparie
# chaque caméra OSM d'espace public à la caméra officielle la plus proche (un pour un).
idx_grid = {}
for i in range(n_official):
    c = cams[i]
    idx_grid.setdefault((int(c["la"] * 2000), int(c["lo"] * 2000)), []).append(i)
pairs = []
for j, c in enumerate(osm_cams):
    if c["c"] not in ("public", "pvpp") or c.get("in"):
        continue
    lim = 15 if c["c"] == "pvpp" else 12
    gx, gy = int(c["la"] * 2000), int(c["lo"] * 2000)
    for a in (-1, 0, 1):
        for b in (-1, 0, 1):
            for i in idx_grid.get((gx + a, gy + b), ()):
                dd = dist((c["la"], c["lo"]), (cams[i]["la"], cams[i]["lo"]))
                if dd < lim:
                    pairs.append((dd, i, j))
pairs.sort()
used_off, used_osm = set(), set()
for dd, i, j in pairs:
    if i in used_off or j in used_osm:
        continue
    used_off.add(i)
    used_osm.add(j)
    o = osm_cams[j]
    for k in ("t", "di", "y"):
        if k in o:
            cams[i][k] = o[k]
    if "id" in o:
        cams[i]["oid"] = o["id"]
n_merged = len(used_osm)
osm_cams = [c for j, c in enumerate(osm_cams) if j not in used_osm]

# --- 3b. même caméra saisie deux fois dans OSM (moins de 1,5 m, même catégorie) ---
cell = {}
kept = []
n_twin = 0
for c in osm_cams:
    key = (int(c["la"] * 20000), int(c["lo"] * 20000))
    twin = None
    for a in (-1, 0, 1):
        for b in (-1, 0, 1):
            for q in cell.get((key[0] + a, key[1] + b), ()):
                if q["c"] == c["c"] and dist((c["la"], c["lo"]), (q["la"], q["lo"])) < 1.5:
                    twin = q
    if twin is not None:
        twin["nb"] = twin.get("nb", 1) + 1
        if "u" not in c:
            twin.pop("u", None)  # au moins un relevé récent
        for k in ("t", "di", "o", "y"):
            if k in c and k not in twin:
                twin[k] = c[k]
        n_twin += 1
        continue
    cell.setdefault(key, []).append(c)
    kept.append(c)
cams.extend(kept)
n_osm = len(kept)

# --- 3c. caméras exactement superposées : écartées de 3 m pour rester sélectionnables ---
stack = {}
for c in cams:
    stack.setdefault((round(c["la"], 6), round(c["lo"], 6)), []).append(c)
n_spread = 0
for group in stack.values():
    if len(group) < 2:
        continue
    for k, c in enumerate(group):
        a = 2 * math.pi * k / len(group)
        c["la"] += 3 * math.cos(a) / 111200
        c["lo"] += 3 * math.sin(a) / 73500
        n_spread += 1

for c in cams:
    c["la"] = round(c["la"], 6)
    c["lo"] = round(c["lo"], 6)
    for k in [k for k, v in c.items() if v == ""]:
        del c[k]

counts = {}
for c in cams:
    counts[c["c"]] = counts.get(c["c"], 0) + 1

os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
with open(out_path, "w", encoding="utf-8") as f:
    f.write("window.CAMERAS=")
    json.dump(cams, f, ensure_ascii=False, separators=(",", ":"))
    f.write(";\n")

print("KML officiel:", n_kml, "| compléments BO 2019:", n_add, "(non localisés:", n_miss, ")")
print("OSM gardées:", n_osm, "| fusionnées avec la liste officielle:", n_merged, "| saisies en double:", n_twin,
      "| radars en double:", n_dup, "| hors service ou non-caméras:", n_skip, "| écartées de 3 m:", n_spread)
print("relevés anciens à confirmer:", sum(1 for c in cams if c.get("u")))
print("Total:", len(cams), counts)
