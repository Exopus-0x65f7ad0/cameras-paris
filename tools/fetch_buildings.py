"""Télécharge les bâtiments de Paris (OpenStreetMap, via Overpass) par dalles, pour build_fov.py.

Usage : python -I tools/fetch_buildings.py <buildings.json> [relations]

« out geom » (et non « out tags geom ») : il faut les membres des relations, sinon les
bâtiments à cour intérieure arrivent sans contour. Avec « relations », seules les relations
sont téléchargées et remplacent celles du fichier existant.
"""
import json
import sys
import time
import urllib.parse
import urllib.request

S, N, W, E = 48.812, 48.906, 2.220, 2.474
NX, NY = 5, 4
API = "https://overpass-api.de/api/interpreter"
ONLY_REL = len(sys.argv) > 2 and sys.argv[2] == 'relations'
seen, out = set(), []
if ONLY_REL:
    out = [e for e in json.load(open(sys.argv[1], encoding='utf-8'))['elements'] if e['type'] != 'relation']
    seen = {(e['type'], e['id']) for e in out}
for iy in range(NY):
    for ix in range(NX):
        s, n = S + (N - S) * iy / NY, S + (N - S) * (iy + 1) / NY
        w, e = W + (E - W) * ix / NX, W + (E - W) * (ix + 1) / NX
        q = (f'[out:json][timeout:170];(relation["building"]({s},{w},{n},{e});relation["building:part"]({s},{w},{n},{e}););out geom qt;' if ONLY_REL else
             f'[out:json][timeout:170];(way["building"]({s},{w},{n},{e});relation["building"]({s},{w},{n},{e});'
             f'way["building:part"]({s},{w},{n},{e});relation["building:part"]({s},{w},{n},{e}););out geom qt;')
        for attempt in range(8):
            try:
                req = urllib.request.Request(API, data=urllib.parse.urlencode({"data": q}).encode(),
                                             headers={"User-Agent": "paris-camera-map/1.0"})
                els = json.load(urllib.request.urlopen(req, timeout=200))["elements"]
                break
            except Exception as ex:  # serveur occupé : on attend et on réessaie
                print("  nouvel essai", iy, ix, type(ex).__name__, flush=True)
                time.sleep(20 + 15 * attempt)
        else:
            sys.exit(f"dalle {iy},{ix} : échec")
        for el in els:
            k = (el["type"], el["id"])
            if k not in seen:
                seen.add(k)
                out.append(el)
        print(f"dalle {iy},{ix} : {len(els)} objets, total {len(out)}", flush=True)
        time.sleep(3)
json.dump({"elements": out}, open(sys.argv[1], "w", encoding="utf-8"))
print("écrit", len(out))
