"""Fusionne une carte Google My Maps (export KML) dans data/cameras.js, sans doublon.

Usage : python -I tools/merge_gmap.py <carte.kml> data/cameras.js

Export KML d'une carte : https://www.google.com/maps/d/kml?mid=<identifiant>&forcekml=1

Une caméra de la carte est un doublon si elle porte un numéro déjà présent dans la base,
ou, à défaut de numéro, si elle se trouve à moins de NEAR mètres d'une caméra de la base.
Seules les caméras réellement nouvelles sont ajoutées (source « gm »).
"""
import json
import math
import re
import sys

NEAR = 12.0


def metres(a, b):
    return math.hypot((a[0] - b[0]) * 111320 * math.cos(math.radians(a[1])), (a[1] - b[1]) * 110574)


def main():
    kml_path, cams_path = sys.argv[1:3]
    kml = open(kml_path, encoding="utf-8").read()
    src = open(cams_path, encoding="utf-8").read()
    head, tail = src[:src.index("[")], src[src.rindex("]") + 1:]
    cams = json.loads(src[src.index("["):src.rindex("]") + 1])
    by_id = {str(c["id"]): c for c in cams if c.get("id")}

    same = moved = added = 0
    shifts = []
    for pm in re.findall(r"<Placemark>(.*?)</Placemark>", kml, re.S):
        co = re.search(r"<coordinates>\s*([-\d.]+),([-\d.]+)", pm)
        if not co:
            continue
        lon, lat = float(co.group(1)), float(co.group(2))
        field = lambda k: (re.search(k + r": ([^<\]]*)", pm) or [None, ""])[1].strip()
        num = field("NUM.RO")
        c = by_id.get(num) if num else None
        if c is None:
            near = min(cams, key=lambda x: metres((lon, lat), (x["lo"], x["la"])))
            if metres((lon, lat), (near["lo"], near["la"])) < NEAR:
                c = near
        if c is not None:
            d = metres((lon, lat), (c["lo"], c["la"]))
            same += 1
            if d > 1:
                moved += 1
                shifts.append((c["id"], c["n"], round(d, 1)))
            continue
        cp = field("ARRONDISSE")
        new = {"la": round(lat, 6), "lo": round(lon, 6), "c": "pvpp", "n": field("LOCALISATI") or "Caméra",
               "id": num, "cp": cp, "d": field("MISE_EN_SE"), "o": "Préfecture de police de Paris", "s": "gm"}
        cams.append(new)
        if num:
            by_id[num] = new
        added += 1

    print(f"déjà dans la base : {same} | ajoutées : {added} | même numéro mais repère déplacé de plus de 1 m : {moved}")
    for s in shifts:
        print("  repère déplacé :", *s, "m (position de l'export officiel conservée)")
    if added:
        with open(cams_path, "w", encoding="utf-8") as f:
            f.write(head + json.dumps(cams, ensure_ascii=False, separators=(",", ":")) + tail)
        print("écrit", len(cams), "caméras")


if __name__ == "__main__":
    main()
