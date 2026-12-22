"""Télécharge le relief et les hauteurs mesurées au laser autour des caméras (IGN, Géoplateforme).

Usage : python -I tools/fetch_relief.py data/cameras.js <dossier>

Écrit dans <dossier> :
  mnt_<i>_<j>.npy  altitude du sol (LiDAR HD, 2 m), centimètres, int16
  mnh_<i>_<j>.npy  hauteur au-dessus du sol (LiDAR HD, 0,5 m), centimètres, int16
  ponts.json       [[lon, lat, z, ...], ...]  contours des ponts avec leur altitude (BD TOPO)
  routes.json      [[lon, lat, ...], ...]     axes des rues ouvertes (BD TOPO)
Les fichiers déjà présents ne sont pas retéléchargés.
"""
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np

S, N, W, E = 48.812, 48.906, 2.220, 2.474
BOX = [float(v) for v in os.environ.get("ZONE", f"{S},{N},{W},{E}").split(",")]   # ponts et rues ; la grille des dalles, elle, ne bouge pas
DX, DY = 0.0135, 0.009          # taille d'une dalle en degrés (environ 990 x 995 m)
SIZE = {"mnt": 500, "mnh": 2000}
LAYER = "IGNF_LIDAR-HD_%s_ELEVATION.ELEVATIONGRIDCOVERAGE.LAMB93"
MARGIN = 200.0                  # m autour de chaque caméra
UA = {"User-Agent": "paris-camera-map/1.0"}


def get(url, params, timeout=120):
    for attempt in range(6):
        try:
            req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params), headers=UA)
            return urllib.request.urlopen(req, timeout=timeout).read()
        except Exception as ex:  # serveur occupé : on attend et on réessaie
            print("  nouvel essai", type(ex).__name__, flush=True)
            time.sleep(4 + 8 * attempt)
    sys.exit("échec : " + url)


def tiles(cams):
    out = set()
    for c in cams:
        if c.get("nz"):              # pas de zone à calculer
            continue
        a, b = MARGIN / (111320 * math.cos(math.radians(c["la"]))), MARGIN / 110574
        for lo in (c["lo"] - a, c["lo"] + a):
            for la in (c["la"] - b, c["la"] + b):
                out.add((math.floor((lo - W) / DX), math.floor((la - S) / DY)))
    return sorted(out)


def fetch_tile(job):
    kind, i, j, folder = job
    path = os.path.join(folder, f"{kind}_{i}_{j}.npy")
    if os.path.exists(path):
        return
    n = SIZE[kind]
    w, s = W + i * DX, S + j * DY
    raw = get("https://data.geopf.fr/wms-r/wms", {
        "SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetMap", "LAYERS": LAYER % kind.upper(), "STYLES": "",
        "CRS": "EPSG:4326", "BBOX": f"{s:.6f},{w:.6f},{s + DY:.6f},{w + DX:.6f}", "WIDTH": n, "HEIGHT": n,
        "FORMAT": "image/x-bil;bits=32"})
    if len(raw) != n * n * 4:
        sys.exit(f"dalle {kind} {i},{j} : réponse inattendue {raw[:200]!r}")
    a = np.frombuffer(raw, "<f4").reshape(n, n)[::-1]          # ligne 0 = sud
    a = np.where((a > -50) & (a < 320), a, np.nan)
    np.save(path + ".tmp.npy", np.where(np.isnan(a), -32768, np.round(a * 100)).astype(np.int16))
    os.replace(path + ".tmp.npy", path)


def wfs(layer, props, keep):
    out, start = [], 0
    while True:
        d = json.loads(get("https://data.geopf.fr/wfs/ows", {
            "SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature", "TYPENAMES": "BDTOPO_V3:" + layer,
            "BBOX": f"{BOX[0]},{BOX[2]},{BOX[1]},{BOX[3]},urn:ogc:def:crs:EPSG::4326", "SRSNAME": "EPSG:4326", "PROPERTYNAME": props,
            "OUTPUTFORMAT": "application/json", "COUNT": 5000, "STARTINDEX": start, "SORTBY": "cleabs"}))["features"]
        for f in d:
            if keep(f["properties"]) and f.get("geometry"):
                out.append(f["geometry"])
        if len(d) < 5000:
            return out
        start += 5000


def main():
    cams_path, folder = sys.argv[1:3]
    os.makedirs(folder, exist_ok=True)
    s = open(cams_path, encoding="utf-8").read()
    cams = json.loads(s[s.index("["):s.rindex("]") + 1])
    p = os.path.join(folder, "ponts.json")
    if not os.path.exists(p):
        g = wfs("construction_surfacique", "nature,geometrie", lambda q: q.get("nature") == "Pont")
        rings = [[v for pt in poly[0] for v in pt] for m in g for poly in (m["coordinates"] if m["type"] == "MultiPolygon" else [m["coordinates"]])]
        json.dump(rings, open(p, "w"))
        print("ponts:", len(rings), flush=True)
    p = os.path.join(folder, "routes.json")
    if not os.path.exists(p):
        # ni souterrain, ni simple sentier ou escalier
        g = wfs("troncon_de_route", "nature,position_par_rapport_au_sol,geometrie",
                lambda q: not str(q.get("position_par_rapport_au_sol", "0")).startswith("-") and q.get("nature") not in ("Sentier", "Escalier"))
        lines = [[v for pt in ln for v in pt[:2]] for m in g for ln in (m["coordinates"] if m["type"] == "MultiLineString" else [m["coordinates"]])]
        json.dump(lines, open(p, "w"))
        print("tronçons de rue:", len(lines), flush=True)
    t = tiles(cams)
    jobs = [(k, i, j, folder) for k in ("mnt", "mnh") for i, j in t]
    print("dalles:", len(jobs), flush=True)
    with ThreadPoolExecutor(6) as ex:
        for n, _ in enumerate(ex.map(fetch_tile, jobs)):
            if n % 40 == 0:
                print(n, "/", len(jobs), flush=True)
    print("terminé")


if __name__ == "__main__":
    main()
