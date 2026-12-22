"""Tests du calcul de champ de vision.

  python -I tools/test_fov.py                       -> scènes synthétiques
  python -I tools/test_fov.py data/cameras.js <buildings.json> [walls.json [heights.json [relief/]]] [n]
                                                    -> en plus, contrôle indépendant sur n caméras réelles
"""
import math
import os
import random
import sys

import numpy as np
from shapely.geometry import Point

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_fov as F  # noqa: E402

fails = 0


def check(name, cond, detail=""):
    global fails
    if __name__ != "__main__":          # processus de calcul : les scènes sont déjà contrôlées
        return
    print(("ok   " if cond else "ECHEC"), name, detail)
    fails += not cond


def box(x0, y0, x1, y1):
    return [(x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)]


def scene(*boxes):
    segs, bid = [], []
    for i, b in enumerate(boxes):
        segs += box(*b)
        bid += [i] * 4
    return np.array(segs, dtype=float).reshape(-1, 4), np.array(bid, dtype=np.int64)


def in_poly(res, x, y):
    """(point dans la zone calculée ?, distance signée au contour : > 0 dedans)"""
    p = Point(x, y)
    g = res["geom"]
    inside = g.contains(p)
    d = g.boundary.distance(p) if not g.is_empty else 9.0
    return inside, d if inside else -d


def _cross(ox, oy, x, y, w):
    """Paramètre t (0..1 le long de caméra -> point) des croisements avec les segments w ; nan sinon."""
    dx, dy = x - ox, y - oy
    ax, ay = w[:, 0] - ox, w[:, 1] - oy
    ex, ey = w[:, 2] - w[:, 0], w[:, 3] - w[:, 1]
    den = dx * ey - dy * ex
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (ax * ey - ay * ex) / den
        u = (ax * dy - ay * dx) / den
    hit = (np.abs(den) > 1e-12) & (t > 1e-9) & (t < 1) & (u >= 0) & (u <= 1)
    return np.where(hit, t, np.nan)


def direct_visible(res, x, y):
    """Référence indépendante, point par point : la ligne de visée caméra (à H_CAM m) -> sol
    passe-t-elle au-dessus de tout ce qu'elle croise ?"""
    ox, oy = res["origin"]
    if math.hypot(x - ox, y - oy) > F.R2:
        return False
    w = res["walls"]
    if len(w) and not np.isnan(_cross(ox, oy, x, y, w)).all():
        return False                                  # obstacle haut
    g = res["ground"]
    goal = float(g(x, y)) + F.H_TGT                   # altitude visée
    ls, lb, lt = res["low"]
    if len(ls):
        if F.inside_any(np.array([[x, y]]), ls, lb)[0]:
            return False                              # sur l'emprise d'un obstacle bas
        t = _cross(ox, oy, x, y, ls)
        if (lt > F.H_CAM + (goal - F.H_CAM) * t).any():   # la visée passe sous le faîte
            return False
    ws, wt = res["lwalls"]
    if len(ws):
        t = _cross(ox, oy, x, y, ws)
        if ((wt < F.H_TALL) & (wt > F.H_CAM + (goal - F.H_CAM) * t)).any():
            return False
    if g.z is not None:                               # le terrain coupe-t-il la visée ?
        t = np.linspace(0, 1, 400)[1:-1]
        if (g(ox + t * (x - ox), oy + t * (y - oy)) > F.H_CAM + (goal - F.H_CAM) * t + 0.05).any():
            return False
    return True


# ------------------------------------------------------------ scènes synthétiques
e, eb = scene()
r = F.compute(0, 0, e, eb)
check("terrain nu : disque complet", abs(r["area"] - math.pi * F.R2 ** 2) / (math.pi * F.R2 ** 2) < 1e-3, f"{r['area']:.0f} m²")

s, b = scene((-500, 10, 500, 30))
r = F.compute(0, 0, s, b)
ymax = r["geom"].bounds[3]
check("mur au nord à 10 m : rien au-delà", ymax <= 10 + 1e-3, f"y max {ymax:.3f}")
half = math.pi * F.R2 ** 2 / 2
check("mur au nord : aire = demi-disque + bande", half < r["area"] < half + 2 * F.R2 * 10 + 1, f"{r['area']:.0f}")

s, b = scene((-10, -10, 10, -9), (-10, 9, 10, 10), (-10, -9, -9, 9), (9, -9, 10, 9))
r = F.compute(0, 0, s, b)
check("cour fermée 18 x 18 m : aire 324 m²", abs(r["area"] - 324) < 1, f"{r['area']:.1f}")

s, b = scene((-5, 20, 5, 30))
r = F.compute(0, 0, s, b)
check("pilier : derrière = caché", not in_poly(r, 0, 60)[0] and not direct_visible(r, 0, 60))
check("pilier : devant = vu", in_poly(r, 0, 15)[0] and direct_visible(r, 0, 15))
check("pilier : à côté = vu", in_poly(r, 40, 60)[0] and direct_visible(r, 40, 60))
check("pilier : intérieur = caché", not in_poly(r, 0, 25)[0])
shadow = 10 * 10 + (F.R2 ** 2 - 30 ** 2) * math.atan(5 / 30)   # approx. de l'ombre portée
check("pilier : aire perdue plausible", 0.5 * shadow < math.pi * F.R2 ** 2 - r["area"] < 2 * shadow)

s, b = scene((-60, 20, -0.3, 40), (0.3, 20, 60, 40))
r = F.compute(0, 0, s, b)
check("interstice de 0,6 m entre immeubles : refermé", not in_poly(r, 0, 80)[0] and r["bridges"] > 0)
s, b = scene((-60, 20, -2, 40), (2, 20, 60, 40))
r = F.compute(0, 0, s, b)
check("passage de 4 m : la vue passe", in_poly(r, 0, 80)[0] and r["bridges"] == 0)

s, b = scene((-20, -3, 20, 30))
r = F.compute(0, 0, s, b)
ox, oy = r["origin"]
check("point officiel dans un immeuble : ressorti côté rue", oy < -3 - F.CLEAR + 0.6 and abs(ox) < 1.5 and r["moved"] > 0, f"origine {ox:.1f},{oy:.1f}")
check("... et ne voit pas à travers l'immeuble", not in_poly(r, 0, 60)[0] and in_poly(r, 0, -60)[0])

s, b = scene((-20, 0.5, 20, 30))
r = F.compute(0, 0, s, b)
check("point collé à la façade : écarté de 2 m", abs(r["origin"][1] - (0.5 - F.CLEAR)) < 0.6, f"{r['origin']}")

s, b = scene((-300, 8, -8, 300), (8, 8, 300, 300), (-300, -300, -8, -8), (8, -300, 300, -8))
r = F.compute(0, 0, s, b)
check("carrefour : voit les 4 rues jusqu'au bout", all(in_poly(r, x, y)[0] for x, y in ((0, 140), (0, -140), (140, 0), (-140, 0))))
check("carrefour : ne voit pas derrière les angles", not any(in_poly(r, x, y)[0] for x, y in ((60, 60), (-60, 60), (60, -60), (-60, -60), (30, 100))))
check("carrefour : aire = croix de 16 m", abs(r["area"] - (4 * 16 * 142 + 256)) / (4 * 16 * 142) < 0.08, f"{r['area']:.0f}")

s, b = scene((-60, 20, -1.1, 40), (1.1, 20, 60, 40))
r = F.compute(0, 0, s, b)
check("fente de 2,2 m entre deux immeubles à 20 m : la vue passe", in_poly(r, 0, 80)[0])
s, b = scene((-60, 20, -1.1, 40), (1.1, 20, 60, 40), (-0.5, 60, 60, 70))
r = F.compute(0, 0, s, b)
check("fente dont il ne reste que 0,6 m de vue : ignorée", not in_poly(r, -0.9, 100)[0] and r["raw_area"] > r["area"])
s, b = scene((-300, 8, -8, 300), (8, 8, 300, 300), (-300, -300, -8, -8), (8, -300, 300, -8))
r = F.compute(0, 0, s, b)

# ---- hauteurs : obstacles plus bas que la caméra
H = F.H_CAM
s2, b2 = scene((-5, 20, 5, 30))
r = F.compute(0, 0, s2, b2, lh=np.full(4, 3.0))
lim = 30 * (H - F.H_TGT) / (H - 3)
check("remise de 3 m : emprise cachée", not in_poly(r, 0, 25)[0])
check("remise de 3 m : sol caché juste derrière", not in_poly(r, 0, lim - 3)[0] and not direct_visible(r, 0, lim - 3), f"ombre jusqu'à {lim:.0f} m")
check("remise de 3 m : sol revu au-delà de l'ombre", in_poly(r, 0, lim + 3)[0] and direct_visible(r, 0, lim + 3))
check("remise de 3 m : devant et à côté = vu", in_poly(r, 0, 15)[0] and in_poly(r, 40, 60)[0])
rt = F.compute(0, 0, s2, b2)
check("même emprise, hauteur inconnue : tout est caché derrière", not in_poly(rt, 0, lim + 3)[0] and rt["area"] < r["area"])
r = F.compute(0, 0, s2, b2, lh=np.full(4, 5.8))
check("bâtiment de 5,8 m (presque la caméra) : coupe la vue", not in_poly(r, 0, 140)[0])

wl = np.array([[-200.0, 20, 200, 20]])
e0, eb0 = scene()
r = F.compute(0, 0, e0, eb0, wsegs=wl, whs=np.array([2.0]))
lim = 20 * (H - F.H_TGT) / (H - 2)
check("mur de 2 m à 20 m : bande cachée derrière", not in_poly(r, 0, lim - 2)[0] and not direct_visible(r, 0, lim - 2), f"jusqu'à {lim:.0f} m")
check("mur de 2 m : au-delà, le sol est vu", in_poly(r, 0, lim + 2)[0] and in_poly(r, 0, 120)[0] and direct_visible(r, 0, 120))
check("mur de 2 m : deux morceaux (devant, derrière)", len(r["geom"].geoms) == 2, str(len(r["geom"].geoms)))
r = F.compute(0, 0, e0, eb0, wsegs=wl, whs=np.array([0.5 + F.H_TALL]))
check("mur plus haut que la caméra : rien derrière", not in_poly(r, 0, 120)[0])

s, b = scene((-300, 8, -8, 300), (8, 8, 300, 300), (-300, -300, -8, -8), (8, -300, 300, -8))
r = F.compute(0, 0, s, b)
check("zone d'identification = zone visible à moins de R1", abs(r["near"].area - (4 * 16 * (F.R1 - 8) + 256)) / r["near"].area < 0.05 and r["near"].difference(r["geom"]).area < 0.5, f"{r['near'].area:.0f} m²")

# ---- relief
g = np.arange(-F.HALF, F.HALF + 0.1, F.STEP)
GX, GY = np.meshgrid(g, g)
r = F.compute(0, 0, e0, eb0, z=np.where(GY > 20, 27.0, 35.0))
lim = 20 * (H + 8 - F.H_TGT) / H          # pied d'un quai de 8 m dont le bord est à 20 m
check("berge 8 m plus bas : pied du quai caché", not in_poly(r, 0, 23)[0] and not direct_visible(r, 0, 23), f"jusqu'à {lim:.0f} m")
check("berge 8 m plus bas : vue au-delà", in_poly(r, 0, lim + 4)[0] and in_poly(r, 0, -100)[0])
r = F.compute(0, 0, e0, eb0, z=50 - 0.06 * GY)
check("rue en pente régulière : tout reste visible", abs(r["area"] - math.pi * F.R2 ** 2) / (math.pi * F.R2 ** 2) < 2e-3)
ru = F.compute(0, 0, e0, eb0, z=50 + 0.05 * np.clip(GY - 20, 0, None), wsegs=wl, whs=np.array([2.0]))
rd = F.compute(0, 0, e0, eb0, z=50 - 0.05 * np.clip(GY - 20, 0, None), wsegs=wl, whs=np.array([2.0]))
r0 = F.compute(0, 0, e0, eb0, z=50 + 0.0 * GY, wsegs=wl, whs=np.array([2.0]))
rf = F.compute(0, 0, e0, eb0, wsegs=wl, whs=np.array([2.0]))
check("terrain plat mesuré = terrain plat supposé", abs(r0["area"] - rf["area"]) / rf["area"] < 1e-3)
check("mur, terrain qui monte derrière : ombre plus courte que s'il descend", ru["area"] > r0["area"] + 100 > rd["area"] + 200, f"{ru['area']:.0f} > {r0['area']:.0f} > {rd['area']:.0f}")
s2, b2 = scene((-5, 20, 5, 30))
r = F.compute(0, 0, s2, b2, lh=np.full(4, 9.0), z=50 - 0.3 * np.clip(GY, 0, None))
check("bâtiment de 9 m en contrebas : on voit par-dessus", r["low"][2].size == 4)
r = F.compute(0, 0, *scene((-30, -30, 30, 30)), lh=np.full(4, 6.5), z=30 + 0 * GX, deck=36.5)
check("caméra sur une dalle : non déplacée, non enfermée", r["moved"] == 0 and in_poly(r, 0, 25)[0])
s3, b3 = scene((-60, 4, 60, 5), (-60, 30, 60, 31), (-60, 5, -59, 30), (59, 5, 60, 30), (-60, -9, 60, 3.9))
rd3 = np.array([[-200.0, -16, 200, -16]])
r = F.compute(0, 0, s3, b3, roads=rd3)
check("point dans un immeuble entre cour et rue : replacé côté rue", r["origin"][1] < -9, str(r["origin"]))
s2, b2 = scene((-60, 20, -0.3, 40), (0.3, 20, 60, 40))
r = F.compute(0, 0, s2, b2, lh=np.full(8, 3.0))
check("interstice entre deux remises basses : pas de mur géant", in_poly(r, 0, 130)[0])

s, b = scene((-300, 8, -8, 300), (8, 8, 300, 300), (-300, -300, -8, -8), (8, -300, 300, -8))
r = F.compute(0, 0, s, b)
# encodage : la simplification ne déplace pas le contour de plus de la tolérance
enc = F.encode(r)
from shapely.geometry import Polygon  # noqa: E402
ring = np.array(enc[3][0][0]).reshape(-1, 2) / 10
dec = Polygon(ring)
check("encodage : aire conservée à 1 % près", abs(dec.area - r["area"]) / r["area"] < 0.01, f"{dec.area:.0f} / {r['area']:.0f}, {len(ring)} points")
check("encodage : contour à moins de 0,4 m", dec.symmetric_difference(r["geom"]).buffer(-0.4).is_empty)

# ------------------------------------------------------------ caméras réelles
def real(job):
    """Contrôle d'une caméra : (total, à tort visibles, retirés, vus dans un bâtiment, origine dans un bâtiment, pires)"""
    cid, seed, args = job
    rnd = random.Random(seed)
    res = F.compute(**args)
    ox, oy = res["origin"]
    keep = np.vstack([res["low"][0], res["blds"][0]]), np.r_[res["low"][1], res["blds"][1]]
    total = bad = cut = 0
    worst, vis = [], []
    for _ in range(300):
        rr, aa = F.R2 * math.sqrt(rnd.random()), rnd.random() * F.TWO_PI
        x, y = ox + rr * math.sin(aa), oy + rr * math.cos(aa)
        got, margin = in_poly(res, x, y)
        if abs(margin) < 0.3:            # sur le contour (simplification, nettoyage) : indécidable
            continue
        ref = direct_visible(res, x, y)
        total += 1
        if got and not ref:              # annoncé visible alors qu'un obstacle s'interpose
            bad += 1
            worst.append((cid, round(x, 1), round(y, 1), round(margin, 2)))
        elif ref and not got:            # visible mais retiré (échappée étroite, lambeau)
            cut += 1
        if got:
            vis.append((x, y))
    inb = 0
    if vis and len(keep[0]):
        v = np.array(vis)
        inb = int((F.inside_any(v, *keep) & (F.seg_dist(v, keep[0])[0].min(axis=1) > 0.3)).sum())
    return total, bad, cut, inb, bool(len(keep[0]) and F.inside_any(np.array([[ox, oy]]), *keep)[0]), worst


def real_main():
    from concurrent.futures import ProcessPoolExecutor
    cams = F.load_cameras(sys.argv[1])
    paths = [a for a in sys.argv[2:] if not a.isdigit()]
    n = next((int(a) for a in sys.argv[3:] if a.isdigit()), 150)
    data = F.Data(*paths)
    sample = random.Random(7).sample(range(len(cams)), min(n, len(cams)))
    jobs = ((cams[i]["id"], i, data.args(cams[i])) for i in sample)
    with ProcessPoolExecutor(max(1, min(12, (os.cpu_count() or 2) - 3))) as ex:
        out = list(ex.map(real, jobs, chunksize=4))
    total, bad, cut, inb, ino = (sum(o[k] for o in out) for k in range(5))
    worst = [w for o in out for w in o[5]]
    check(f"{len(sample)} caméras réelles : aucun point annoncé visible derrière un obstacle", bad <= total * 0.001, f"{bad} sur {total} points {worst[:8]}")
    check("vues retirées (étroites, lambeaux) : moins de 2 % des points", cut <= total * 0.02, f"{cut} sur {total}")
    check("aucune caméra placée dans un bâtiment", ino == 0, str(ino))
    check("aucun point « vu » à l'intérieur d'un bâtiment", inb <= total * 0.002, str(inb))


if __name__ == "__main__":
    if len(sys.argv) >= 3:
        real_main()
    print("\n%d échec(s)" % fails)
    sys.exit(1 if fails else 0)
