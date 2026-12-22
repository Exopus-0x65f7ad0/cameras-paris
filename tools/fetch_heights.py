"""Télécharge les hauteurs mesurées des bâtiments de Paris (IGN, BD TOPO, service WFS de la
Géoplateforme) pour build_fov.py.

Usage : python -I tools/fetch_heights.py <heights.json>
Sortie : [[hauteur_m, [lon, lat, lon, lat, ...]], ...]  (contour extérieur de chaque bâtiment)
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request

S, N, W, E = 48.812, 48.906, 2.220, 2.474
if os.environ.get("ZONE"):             # "sud,nord,ouest,est" : une petite zone au lieu de tout Paris (fov_new.py)
    S, N, W, E = map(float, os.environ["ZONE"].split(","))
NX, NY, PAGE = (1, 1, 5000) if os.environ.get("ZONE") else (8, 6, 5000)
API = "https://data.geopf.fr/wfs/ows"
seen, out = set(), []
for iy in range(NY):
    for ix in range(NX):
        s, n = S + (N - S) * iy / NY, S + (N - S) * (iy + 1) / NY
        w, e = W + (E - W) * ix / NX, W + (E - W) * (ix + 1) / NX
        start = 0
        while True:
            q = {"SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature", "TYPENAMES": "BDTOPO_V3:batiment",
                 "BBOX": f"{s},{w},{n},{e},urn:ogc:def:crs:EPSG::4326", "SRSNAME": "EPSG:4326",
                 "PROPERTYNAME": "hauteur,geometrie", "OUTPUTFORMAT": "application/json",
                 "COUNT": PAGE, "STARTINDEX": start, "SORTBY": "cleabs"}
            for attempt in range(6):
                try:
                    req = urllib.request.Request(API + "?" + urllib.parse.urlencode(q), headers={"User-Agent": "paris-camera-map/1.0"})
                    feats = json.load(urllib.request.urlopen(req, timeout=120))["features"]
                    break
                except Exception as ex:
                    print("  nouvel essai", iy, ix, start, type(ex).__name__, flush=True)
                    time.sleep(10 + 10 * attempt)
            else:
                sys.exit(f"dalle {iy},{ix} : échec")
            for f in feats:
                if f["id"] in seen:
                    continue
                seen.add(f["id"])
                h = f["properties"].get("hauteur")
                g = f.get("geometry")
                if h is None or not g:
                    continue
                polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
                for p in polys:
                    out.append([h, [round(v, 7) for pt in p[0] for v in pt[:2]]])
            if len(feats) < PAGE:
                break
            start += PAGE
        print(f"dalle {iy},{ix} : total {len(out)}", flush=True)
json.dump(out, open(sys.argv[1], "w", encoding="utf-8"), separators=(",", ":"))
print("écrit", len(out))
