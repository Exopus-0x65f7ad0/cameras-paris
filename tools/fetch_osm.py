"""Prépare les bâtiments et les murs de Paris (OpenStreetMap) pour build_fov.py.

Usage : python -I tools/fetch_osm.py <buildings.json> <walls.json> <extrait.osm.pbf>

L'extrait est celui d'Île-de-France, refait chaque jour par Geofabrik (environ 340 Mo). S'il est déjà là,
il n'est pas retéléchargé.
"""
import json
import os
import shutil
import sys
import urllib.request

import osmium

S, N, W, E = 48.812, 48.906, 2.220, 2.474
URL = "https://download.geofabrik.de/europe/france/ile-de-france-latest.osm.pbf"
WALLS = {"wall", "city_wall", "retaining_wall", "hedge"}


def download(path):
    if os.path.exists(path):
        return
    req = urllib.request.Request(URL, headers={"User-Agent": "paris-camera-map/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r, open(path + ".part", "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
        if r.length:
            sys.exit("téléchargement incomplet")
    os.replace(path + ".part", path)


def inside(line):
    la, lo = [p["lat"] for p in line], [p["lon"] for p in line]
    return bool(line) and max(la) >= S and min(la) <= N and max(lo) >= W and min(lo) <= E


def geometry(way):
    return [{"lat": round(n.lat, 7), "lon": round(n.lon, 7)} for n in way.nodes if n.location.valid()]


def main():
    out_buildings, out_walls, pbf = sys.argv[1:4]
    download(pbf)

    relations, members = [], {}
    for r in osmium.FileProcessor(pbf, osmium.osm.RELATION).with_filter(osmium.filter.KeyFilter("building", "building:part")):
        m = [(x.ref, x.role) for x in r.members if x.type == "w"]
        relations.append((r.id, dict(r.tags), m))
        members.update((ref, None) for ref, _ in m)

    buildings, walls = [], []
    keys = "building", "building:part", "barrier"
    for w in osmium.FileProcessor(pbf, osmium.osm.NODE | osmium.osm.WAY).with_locations().with_filter(
            osmium.filter.EntityFilter(osmium.osm.WAY)):
        member = w.id in members
        if not member and not any(k in w.tags for k in keys):
            continue
        g = geometry(w)
        if member:
            members[w.id] = g
        if not inside(g):
            continue
        e = {"type": "way", "id": w.id, "geometry": g, "tags": dict(w.tags)}
        if "building" in w.tags or "building:part" in w.tags:
            buildings.append(e)
        if w.tags.get("barrier") in WALLS:
            walls.append(e)
    for i, tags, m in relations:
        ms = [{"type": "way", "ref": ref, "role": role, "geometry": members[ref]} for ref, role in m if members[ref]]
        if any(inside(x["geometry"]) for x in ms):
            buildings.append({"type": "relation", "id": i, "members": ms, "tags": tags})

    print("bâtiments:", len(buildings), "| murs et haies:", len(walls))
    for path, els in (out_buildings, buildings), (out_walls, walls):
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"elements": els}, f)


if __name__ == "__main__":
    main()
