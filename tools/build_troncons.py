"""Écrit data/troncons.json : début, fin et trajet des radars tronçons.

Usage : python tools/build_troncons.py <osm_avg.json>

osm_avg.json : export Overpass des relations enforcement=average_speed avec leurs nœuds (OpenStreetMap, ODbL).
La liste officielle (data/radars.json) décide quels radars existent ; OpenStreetMap ne donne que les deux
bouts, et le trajet par la route est calculé par l'itinéraire IGN. Sans correspondance à moins de 400 m,
ou si le trajet est incohérent, le radar reste un simple point.
"""
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")


def dist(a, b):
    return math.hypot((a[0] - b[0]) * 110574, (a[1] - b[1]) * 111320 * math.cos(math.radians(a[0])))


def route(a, b):
    q = urllib.parse.urlencode({"resource": "bdtopo-osrm", "profile": "car", "optimization": "shortest", "getSteps": "false", "geometryFormat": "geojson",
                                "start": f"{a[1]},{a[0]}", "end": f"{b[1]},{b[0]}"})
    req = urllib.request.Request("https://data.geopf.fr/navigation/itineraire?" + q, headers={"User-Agent": "paris-camera-map/1.0"})
    for wait in (2, 6, None):
        try:
            j = json.load(urllib.request.urlopen(req, timeout=15))
            break
        except OSError:                                 # panne passagère du service
            if wait is None:
                raise
            time.sleep(wait)
    return j["distance"], [[round(y, 5), round(x, 5)] for x, y in j["geometry"]["coordinates"]]


def shift(a, b, w):
    """a et b décalés de w mètres vers la droite du trajet."""
    k = 111320 * math.cos(math.radians(a[0]))
    y, x = (b[0] - a[0]) * 110574, (b[1] - a[1]) * k
    n = math.hypot(x, y)
    dy, dx = -x / n * w / 110574, y / n * w / k
    return (a[0] + dy, a[1] + dx), (b[0] + dy, b[1] + dx)


def main():
    els = json.load(open(sys.argv[1], encoding="utf-8"))
    nodes = {e["id"]: (e["lat"], e["lon"]) for e in els if e["type"] == "node"}
    rels = []
    for e in els:
        if e["type"] == "relation":
            m = [(x["role"], nodes[x["ref"]]) for x in e["members"] if x["type"] == "node" and x["ref"] in nodes]
            ends = {r: p for r, p in m}
            if "from" in ends and "to" in ends:
                rels.append((e["id"], e["tags"].get("maxspeed", ""), ends["from"], ends["to"], [p for _, p in m]))
    out, no, used = {}, [], set()
    for r in json.load(open(os.path.join(DATA, "radars.json"), encoding="utf-8"))["r"]:
        if r["t"] != "ETVM":
            continue
        here = (r["la"], r["lo"])
        near = sorted((min(dist(here, p) for p in x[4]), x) for x in rels)
        near = [x for d, x in near if d < 400 and x[1] in ("", str(r.get("v", "")))]
        near.sort(key=lambda x: x[0] in used)           # deux radars face à face : un sens chacun
        for rid, _, a, b, _ in near:
            straight = dist(a, b)
            length, line = route(a, b)
            for w in (12, 25, -12):                     # détour = départ accroché à la chaussée d'en face : on décale vers la droite
                if length < 1.15 * straight:
                    break
                time.sleep(0.3)
                a2, b2 = shift(a, b, w)
                other, way = route(a2, b2)
                if other < length:
                    length, line = other, way
            time.sleep(0.3)
            gap = max(dist(line[0], a), dist(line[-1], b))
            print(r["i"], rid, "ligne droite", round(straight), "m | route", round(length), "m | écart", round(gap), "m")
            if 300 < length < 30000 and length < 1.3 * straight + 200 and gap < 60:
                out[r["i"]] = {"m": round(length), "p": line, "o": rid}
                used.add(rid)
                break
        if r["i"] not in out:
            no.append(r["i"])
    print(len(out), "tronçons tracés | sans extrémités connues :", len(no), no)
    with open(os.path.join(DATA, "troncons.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, separators=(",", ":"))


if __name__ == "__main__":
    main()
