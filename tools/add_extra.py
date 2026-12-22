"""Ajoute à la base les caméras retirées, temporaires et hors de Paris.

Usage : python -X utf8 tools/add_extra.py <base 2023.js> <ancienne base.js> <hors_paris.json> <sortie.js> <a_calculer.js>

c : "ret" (retirée ou autorisation finie), "tmp" (temporaire, e = date de fin), "hp" (hors de Paris).
nz = 1 : pas de zone calculée (bâtiments et murs non téléchargés à cet endroit, ou caméra non fixe).
"""
import json
import sys
import urllib.parse
import urllib.request

PP = "Préfecture de police de Paris"
# Arrêtés du préfet de police publiés au Bulletin officiel de la Ville de Paris : (arrêté, adresse, cp, fin, nombre, verbalisation)
TMP = [
    ("2026-1842", "6 place Possoz", "75016", "2027-12-17", 1, 0),
    ("2026-1470", "16 rue Balard", "75015", "2027-02-22", 2, 0),
    ("2026-1475", "278 rue du Faubourg Saint-Antoine", "75012", "2027-02-24", 1, 0),
    ("2026-1471", "3 rue Riquet", "75019", "2027-02-23", 1, 0),
    ("2026-1678", "124 boulevard de Magenta", "75010", "2026-12-21", 1, 1),
    ("2026-1486", "15 rue Marie-Andrée Lagroua Weill-Hallé", "75013", "2026-11-29", 1, 0),
]


def rd(p):
    s = open(p, encoding="utf-8").read()
    return json.loads(s[s.index("["):s.rindex("]") + 1])


POSSOZ = [48.8592556, 2.2773991, 1]       # place Possoz, absente de la Base Adresse Nationale : croisement voisin


def ban(q, cp):
    if "Possoz" in q:
        return POSSOZ
    u = "https://data.geopf.fr/geocodage/search?" + urllib.parse.urlencode({"q": q + " Paris", "postcode": cp, "limit": 1})
    f = json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "paris-camera-map/1.0"}), timeout=20))["features"][0]
    q2 = f["properties"]
    if q2["score"] < 0.8 or q2["type"] != "housenumber":
        if q[0].isdigit():                       # numéro inconnu : la rue ou la place seule
            return ban(q.split(" ", 1)[1], cp)[:2] + [1]
        assert q2["score"] > 0.8, (q, q2)
    return f["geometry"]["coordinates"][::-1] + [0]


def main():
    base, old, hp = rd(sys.argv[1]), rd(sys.argv[2]), json.load(open(sys.argv[3], encoding="utf-8"))
    pos = {(c["la"], c["lo"]) for c in base}
    extra = []
    for c in old:
        if (c["la"], c["lo"]) not in pos and c["id"] != "86974":      # 86974 : doublon du 86874
            c = dict(c, c="ret")
            if c["id"] == "66701":
                c["nz"] = 1
            extra.append(c)
    print("retirées:", [(c["id"], c["n"]) for c in extra])
    for num, adr, cp, end, nb, pv in TMP:
        la, lo, ap = ban(adr, cp)
        extra.append({"la": round(la, 6), "lo": round(lo, 6), "c": "tmp", "e": end, "n": adr, "id": num, "cp": cp, "d": "", "o": PP, "s": "tp",
                      **({"nb": nb} if nb > 1 else {}), **({"pv": 1} if pv else {}), **({"ap": 1} if ap else {})})
        print("  ", num, adr, round(la, 5), round(lo, 5), "approximatif" if ap else "")
    for h in hp:
        extra.append({**h, "c": "hp", "d": "", "o": PP, "s": "ar", "ap": 1})
    for p, L in ((sys.argv[4], base + extra), (sys.argv[5], [c for c in extra if not c.get("nz")])):
        open(p, "w", encoding="utf-8").write("window.CAMERAS=" + json.dumps(L, ensure_ascii=False, separators=(",", ":")) + ";\n")
    print("total:", len(base) + len(extra), "| ajoutées:", len(extra), "| sans zone:", sum(bool(c.get("nz")) for c in extra))


if __name__ == "__main__":
    main()
