"""Refuse un nouveau data/fov.js qui s'écarte trop de l'actuel (téléchargement incomplet, erreur dans les sources).

Usage : python -I tools/compare_fov.py <actuel.js> <nouveau.js>
"""
import json
import statistics
import sys


def rd(p):
    s = open(p, encoding="utf-8").read()
    return json.loads(s[s.index("{"):s.rindex("}") + 1])


a, b = rd(sys.argv[1]), rd(sys.argv[2])
if a["n"] != b["n"]:
    sys.exit(f"nombre de caméras différent : {a['n']} -> {b['n']}")
odd = sum(bool(x[2]) != bool(y[2]) for x, y in zip(a["d"], b["d"]))
if odd:
    sys.exit(f"{odd} caméras ont gagné ou perdu leur zone")
pairs = [(x[2], y[2]) for x, y in zip(a["d"], b["d"]) if x[2]]
ratio = statistics.median(y for _, y in pairs) / statistics.median(x for x, _ in pairs)
moved = sum(abs(y - x) > 0.25 * x for x, y in pairs)
print(f"aire médiane x{ratio:.3f} | {moved} caméras changées de plus de 25 % sur {len(pairs)}")
if not 0.97 < ratio < 1.03 or moved > 0.05 * len(pairs):
    sys.exit("écart trop grand : l'ancien calcul est conservé")
