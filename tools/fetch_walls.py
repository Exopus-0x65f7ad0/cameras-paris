"""Télécharge les murs et haies de Paris (OpenStreetMap, via Overpass) pour build_fov.py.

Usage : python -I tools/fetch_walls.py <walls.json>
"""
import json
import sys
import time
import urllib.parse
import urllib.request

S, N, W, E = 48.812, 48.906, 2.220, 2.474
API = "https://overpass-api.de/api/interpreter"
q = (f'[out:json][timeout:170];way["barrier"~"^(wall|city_wall|retaining_wall|hedge)$"]({S},{W},{N},{E});out tags geom qt;')
for attempt in range(8):
    try:
        req = urllib.request.Request(API, data=urllib.parse.urlencode({"data": q}).encode(),
                                     headers={"User-Agent": "paris-camera-map/1.0"})
        els = json.load(urllib.request.urlopen(req, timeout=200))["elements"]
        break
    except Exception as ex:
        print("  nouvel essai", type(ex).__name__, flush=True)
        time.sleep(20 + 15 * attempt)
else:
    sys.exit("échec")
json.dump({"elements": els}, open(sys.argv[1], "w", encoding="utf-8"))
print("écrit", len(els))
