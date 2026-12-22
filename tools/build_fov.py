"""Calcule hors ligne ce que voit chaque caméra et écrit data/fov.js.

Usage : python -I tools/build_fov.py data/cameras.js <buildings.json> data/fov.js [walls.json [heights.json [relief/]]]

buildings.json, walls.json : OpenStreetMap (fetch_osm.py)
heights.json               : hauteurs et emprises IGN BD TOPO (fetch_heights.py)
relief/                    : altitude du sol, hauteurs laser, ponts, rues (fetch_relief.py)

« Vu » veut dire : une personne à cet endroit (repère à H_TGT m du sol) est en vue directe d'une
caméra posée à H_CAM m au-dessus de son propre sol. Toutes les hauteurs sont ramenées au sol de la
caméra, donc une rue en pente, un quai en contrebas ou un pont comptent.

Méthode, pour chaque caméra :
  1. murs = arêtes de tous les bâtiments à moins de R2 mètres (OSM, plus les bâtiments IGN
     absents d'OSM) ; hauteur saisie, sinon mesurée (IGN, puis laser), sinon supposée haute ;
  2. murs d'enceinte et haies : hauteur mesurée au laser, tronçon par tronçon ;
  3. les interstices de moins de GAP mètres entre deux bâtiments sont refermés, à la hauteur du
     plus bas des deux (défauts de saisie : sans cela la vue « fuit » entre deux mitoyens) ;
  4. la caméra est sur un mât ou une potence : si le point officiel tombe dans un bâtiment ou à
     moins de CLEAR mètres d'une façade, on le ramène à un point libre proche, côté rue ;
     sur une dalle piétonne, le sol de la caméra est la dalle ;
  5. polygone de visibilité exact pour les obstacles hauts : un rayon vers chaque angle de mur
     (juste avant et juste après), plus un balayage régulier ; la vue s'arrête au premier mur ;
     les échappées de moins de SLIT mètres de large sont supprimées ;
  6. obstacle plus bas que la caméra : il cache son emprise et une ombre portée derrière lui, dont
     la longueur est calculée sur le terrain réel ; au-delà, la caméra voit de nouveau ;
  7. relief : les creux masqués par le terrain lui-même (berges sous un quai…) sont retirés ;
  8. nettoyage (lambeaux de moins de 0,8 m de large), simplification, zone d'identification =
     partie à moins de R1 mètres ; stockage en décimètres autour de la caméra.
"""
import json
import math
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import shapely
from shapely.geometry import Point, Polygon
from shapely.ops import polygonize, unary_union

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

KY = 110574.0
R1, R2 = 50.0, 150.0   # portée d'identification, portée de détection (m)
CLEAR = 2.0            # dégagement minimal caméra / façade (m)
GAP = 1.5              # interstice refermé entre deux bâtiments (m)
SLIT = 1.5             # une échappée plus étroite que cela entre deux murs est ignorée (m)
JUMP = 2.0             # saut de distance qui marque un angle de mur (m)
EPS = 1e-4             # écart angulaire de part et d'autre d'un angle de mur (rad)
SWEEP = math.radians(1.0)
TOL = 0.25             # tolérance de simplification (m)
TWO_PI = 2 * math.pi
H_CAM = 6.0            # hauteur de la caméra au-dessus du sol (m)
H_TALL = H_CAM - 0.5   # à partir de cette hauteur, un obstacle coupe complètement la vue
H_TGT = 1.0            # hauteur visée : milieu du corps d'une personne debout (m)
H_MIN = 1.0            # en dessous, un obstacle est ignoré
STEP = 2.0             # pas de la grille de relief (m)
HALF = R2 + 50         # demi-côté de la grille de relief (m)
DECK = re.compile(r"olympiades|beaugrenelle|\bdalle\b", re.I)   # caméras posées sur une dalle
OPEN = 0.4             # demi-largeur des lambeaux supprimés (m)
LOW_KINDS = {"kiosk": 3.0, "shed": 2.5, "hut": 2.5, "garage": 3.0, "garages": 3.0, "toilets": 3.0,
             "greenhouse": 3.0, "service": 3.0, "houseboat": 3.0, "bicycle_parking": 2.5, "cabin": 2.5}
WALL_H = {"wall": 2.2, "city_wall": 4.0, "hedge": 1.6}


def kx(lat):
    return 111320.0 * math.cos(math.radians(lat))


# ---------------------------------------------------------------- bâtiments
def _num(v):
    try:
        return float(str(v).replace(",", ".").split()[0].rstrip("m"))
    except (ValueError, IndexError):
        return None


def blocks_view(tags):
    """Un objet OSM « bâtiment » fait-il obstacle au regard d'une caméra de rue ?"""
    b = tags.get("building", tags.get("building:part", "yes"))
    if b in ("no", "roof", "carport"):          # toitures ouvertes : on voit dessous
        return False
    if tags.get("location") in ("underground", "roof", "rooftop") or tags.get("tunnel"):
        return False
    layer = _num(tags.get("layer"))
    if layer is not None and layer < 0:
        return False
    # Dalle piétonne surélevée cartographiée comme bâtiment (ex. dalle de Beaugrenelle) : les
    # caméras sont posées dessus. « layer >= 1 » seul ne suffit pas : beaucoup d'immeubles
    # ordinaires portent cette étiquette par erreur.
    if layer is not None and layer >= 1 and tags.get("name", "").lower().startswith(("dalle", "terrasse", "passerelle")):
        return False
    mh = _num(tags.get("min_height"))
    ml = _num(tags.get("building:min_level"))
    if (mh is not None and mh >= 4) or (ml is not None and ml >= 2):   # partie en surplomb
        return False
    return True


def height_of(tags):
    """Hauteur estimée (m) ; inf si inconnue (on suppose alors un immeuble)."""
    h = _num(tags.get("height"))
    if h is not None and h > 0:
        return h
    lv = _num(tags.get("building:levels"))
    if lv is not None and lv > 0:
        return 3.0 * lv + 0.5 + 3.0 * (_num(tags.get("roof:levels")) or 0)
    return LOW_KINDS.get(tags.get("building", tags.get("building:part")), math.inf)


def laser_heights(rings, relief):
    """Hauteur médiane du relevé laser à l'intérieur de chaque emprise (nan si non couverte)."""
    out = np.full(len(rings), np.nan)
    for i, sg in enumerate(rings):
        lo, hi = np.minimum(sg[:, :2].min(axis=0), sg[:, 2:].min(axis=0)), np.maximum(sg[:, :2].max(axis=0), sg[:, 2:].max(axis=0))
        gx, gy = np.meshgrid(np.linspace(lo[0], hi[0], 14)[1:-1], np.linspace(lo[1], hi[1], 14)[1:-1])
        pts = np.c_[gx.ravel(), gy.ravel()]
        pts = pts[inside_any(pts, sg, np.zeros(len(sg), dtype=np.int64))]
        if len(pts):
            v = relief.pixels("mnh", pts[:, 0], pts[:, 1])
            if (~np.isnan(v)).any():
                out[i] = np.nanmedian(v)
    return out


def measured_heights(rings, known, path):
    """Hauteur mesurée (IGN, BD TOPO) de chaque bâtiment OSM dont la hauteur n'est pas saisie.

    rings : liste de tableaux (k,4) de segments lon/lat ; known : booléens (hauteur OSM explicite).
    On sonde quelques points à l'intérieur de l'emprise OSM et on prend la médiane des hauteurs
    des bâtiments IGN qui les contiennent. Retourne un tableau (nan si aucun appariement)."""
    data = json.load(open(path, encoding="utf-8"))
    polys = np.array([Polygon(np.array(r, dtype=np.float64).reshape(-1, 2)) for _, r in data if len(r) >= 8], dtype=object)
    hts = np.array([h for h, r in data if len(r) >= 8], dtype=np.float64)
    ok = shapely.is_valid(polys)
    polys, hts = polys[ok], hts[ok]
    tree = shapely.STRtree(polys)
    pts, owner = [], []
    for i, sg in enumerate(rings):
        if known[i]:
            continue
        lat = sg[0, 1]
        k = kx(lat)
        ex, ey = (sg[:, 2] - sg[:, 0]) * k, (sg[:, 3] - sg[:, 1]) * KY
        ln = np.hypot(ex, ey)
        top = np.argsort(-ln)[:4]
        mx, my = (sg[top, 0] + sg[top, 2]) / 2, (sg[top, 1] + sg[top, 3]) / 2
        nx, ny = -ey[top] / np.maximum(ln[top], 1e-9), ex[top] / np.maximum(ln[top], 1e-9)
        cand = np.r_[np.c_[mx + 3 * nx / k, my + 3 * ny / KY], np.c_[mx - 3 * nx / k, my - 3 * ny / KY],
                     [[sg[:, 0].mean(), sg[:, 1].mean()]]]
        px, py = cand[:, 0][:, None], cand[:, 1][:, None]
        ax, ay, bx, by = (sg[:, j][None] for j in range(4))
        dy = by - ay
        with np.errstate(divide="ignore", invalid="ignore"):
            xi = (bx - ax) * (py - ay) / np.where(dy != 0, dy, 1) + ax
        inside = (((ay > py) != (by > py)) & (px < xi)).sum(axis=1) % 2 == 1
        for c in cand[inside]:
            pts.append(c)
            owner.append(i)
    out = np.full(len(rings), np.nan)
    if not pts:
        return out
    pi, gi = tree.query(shapely.points(np.array(pts)), predicate="within")
    owner = np.array(owner)
    by_owner = {}
    for a, g in zip(owner[pi], gi):
        by_owner.setdefault(int(a), []).append(hts[g])
    for i, v in by_owner.items():
        out[i] = float(np.median(v))
    return out


def missing_buildings(els, path):
    """Bâtiments de l'IGN qu'OpenStreetMap ne connaît pas du tout (moins de 10 % recouverts)."""
    osm = []
    for e in els:
        gs = [e.get("geometry")] if e["type"] == "way" else [m.get("geometry") for m in e.get("members", []) if m.get("role") != "inner"]
        osm += [Polygon([(p["lon"], p["lat"]) for p in g]) for g in gs if g and len(g) >= 4 and all(g)]
    osm = shapely.make_valid(np.array(osm, dtype=object))
    data = [(h, r) for h, r in json.load(open(path, encoding="utf-8")) if len(r) >= 8]
    ign = shapely.make_valid(np.array([Polygon(np.array(r).reshape(-1, 2)) for _, r in data], dtype=object))
    area = shapely.area(ign)
    i, j = shapely.STRtree(osm).query(ign, predicate="intersects")
    cov = np.bincount(i, shapely.area(shapely.intersection(ign[i], osm[j])), len(ign)) / np.maximum(area, 1e-15)
    m2 = 111320.0 * 0.658 * KY
    return [(data[k][0], np.array(data[k][1], dtype=np.float64).reshape(-1, 2)) for k in np.flatnonzero((cov < 0.1) & (area * m2 > 15))]


def load_buildings(path, with_heights=False, heights_path=None, relief=None):
    """Retourne (segs[n,4] lon1,lat1,lon2,lat2 ; bid[n]) triés par bâtiment (+ hauteur par segment).

    Hauteur, par ordre de confiance : hauteur saisie dans OSM, hauteur mesurée par l'IGN
    (heights_path), nombre de niveaux OSM, type de construction ; sinon inconnue (= immeuble)."""
    rings, bh, known = [], [], []
    skipped = 0
    els = json.load(open(path, encoding="utf-8"))["elements"]
    for e in els:
        tags = e.get("tags", {})
        if not blocks_view(tags):
            continue
        h = height_of(tags)
        if h < H_MIN:
            continue
        geoms = []
        if e["type"] == "way":
            geoms.append(e.get("geometry") or [])
        elif e["type"] == "relation":
            for m in e.get("members", []):
                if m.get("type") == "way" and m.get("geometry"):
                    geoms.append(m["geometry"])
        mine, deg = [], {}
        for g in geoms:
            for a, b in zip(g, g[1:]):
                if a is None or b is None or (a["lon"] == b["lon"] and a["lat"] == b["lat"]):
                    continue
                mine.append((a["lon"], a["lat"], b["lon"], b["lat"]))
                for k in ((a["lon"], a["lat"]), (b["lon"], b["lat"])):
                    deg[k] = deg.get(k, 0) + 1
        # contour non fermé (objet mal saisi) : ni intérieur ni extérieur définis, on l'écarte
        if not mine or any(v % 2 for v in deg.values()):
            skipped += 1
            continue
        rings.append(np.array(mine, dtype=np.float64))
        bh.append(h)
        hv = _num(tags.get("height"))
        known.append(hv is not None and hv > 0)
    if skipped:
        print("contours de bâtiment non fermés écartés:", skipped)
    bh = np.array(bh, dtype=np.float64)
    if heights_path:
        m = measured_heights(rings, known, heights_path)
        got = ~np.isnan(m)
        print("hauteur inconnue avant IGN: %d | hauteurs IGN rattachées: %d | encore inconnue: %d" % (
            int(np.isinf(bh).sum()), int(got.sum()), int((np.isinf(bh) & ~got).sum())))
        bh = np.where(got, np.maximum(m, 2.5), bh)
        if relief is not None:
            idx = np.flatnonzero(np.isinf(bh))
            las = laser_heights([rings[i] for i in idx], relief)
            fine = las >= 2.5               # moins : bâtiment plus récent que le relevé, on le garde haut
            bh[idx[fine]] = las[fine]
            add = 0
            for h, r in missing_buildings(els, heights_path):
                sg = np.c_[r[:-1], r[1:]]
                sg = sg[(sg[:, :2] != sg[:, 2:]).any(axis=1)]
                las = laser_heights([sg], relief)[0] if len(sg) >= 3 else np.nan
                if not las >= 1.8:          # hors zone, démoli ou simple auvent : rien à cet endroit
                    continue
                rings.append(sg)
                bh = np.r_[bh, max(float(h), 2.5)]
                add += 1
            print("hauteurs laser rattachées: %d | bâtiments IGN absents d'OSM ajoutés: %d" % (int(fine.sum()), add))
    n = np.array([len(r) for r in rings])
    segs = np.vstack(rings) if rings else np.zeros((0, 4))
    bid = np.repeat(np.arange(len(rings), dtype=np.int64), n)
    return (segs, bid, np.repeat(bh, n)) if with_heights else (segs, bid)


def wall_height(g, default, relief):
    """Hauteur d'un mur ou d'une haie d'après le laser. Les échantillons de plus de 4 m sont des
    arbres ou des immeubles voisins : on les écarte ; s'il n'en reste pas assez, valeur type."""
    a = np.array([(p["lon"], p["lat"]) for p in g])
    k = kx(a[0, 1])
    cum = np.r_[0, np.cumsum(np.hypot(np.diff(a[:, 0]) * k, np.diff(a[:, 1]) * KY))]
    t = np.linspace(0, cum[-1], int(np.clip(cum[-1], 3, 80)) + 2)[1:-1]
    x, y = np.interp(t, cum, a[:, 0]), np.interp(t, cum, a[:, 1])
    o = np.array([(i, j) for i in (-0.5, 0, 0.5) for j in (-0.5, 0, 0.5)])
    v = relief.pixels("mnh", x[:, None] + o[:, 0] / k, y[:, None] + o[:, 1] / KY)
    v = v[~np.isnan(v).any(axis=1)].max(axis=1)
    low = v[v <= 4.0]
    if len(v) < 3 or len(low) < 0.3 * len(v):
        return default
    return float(np.median(low))


def load_walls(path, relief=None):
    """Murs et haies (lignes) : (segs[n,4], hauteur[n])."""
    segs, hs, got, low = [], [], 0, 0
    for e in json.load(open(path, encoding="utf-8"))["elements"]:
        tags = e.get("tags", {})
        kind = tags.get("barrier")
        if kind not in WALL_H or tags.get("location") == "underground":
            continue
        g = [p for p in e.get("geometry") or [] if p]
        if len(g) < 2:
            continue
        h = _num(tags.get("height"))
        if h is None and relief is not None:
            h = wall_height(g, WALL_H[kind], relief)
            got += h != WALL_H[kind]
        elif h is None:
            h = WALL_H[kind]
        if h < H_MIN:
            low += 1
            continue
        for a, b in zip(g, g[1:]):
            if a["lon"] != b["lon"] or a["lat"] != b["lat"]:
                segs.append((a["lon"], a["lat"], b["lon"], b["lat"]))
                hs.append(h)
    print("murs et haies mesurés au laser: %d | trop bas pour cacher quelqu'un: %d" % (got, low))
    return np.array(segs, dtype=np.float64).reshape(-1, 4), np.array(hs, dtype=np.float64)


class Grid:
    """Index spatial des segments (cellules d'environ 150 m)."""
    CX, CY = 0.002, 0.00135

    def __init__(self, segs):
        self.cells = {}
        x0 = np.floor(np.minimum(segs[:, 0], segs[:, 2]) / self.CX).astype(int)
        x1 = np.floor(np.maximum(segs[:, 0], segs[:, 2]) / self.CX).astype(int)
        y0 = np.floor(np.minimum(segs[:, 1], segs[:, 3]) / self.CY).astype(int)
        y1 = np.floor(np.maximum(segs[:, 1], segs[:, 3]) / self.CY).astype(int)
        for i in range(len(segs)):
            for cx in range(x0[i], x1[i] + 1):
                for cy in range(y0[i], y1[i] + 1):
                    self.cells.setdefault((cx, cy), []).append(i)

    def near(self, lon, lat, r):
        dlon, dlat = r / kx(lat), r / KY
        out = []
        for cx in range(int(math.floor((lon - dlon) / self.CX)), int(math.floor((lon + dlon) / self.CX)) + 1):
            for cy in range(int(math.floor((lat - dlat) / self.CY)), int(math.floor((lat + dlat) / self.CY)) + 1):
                out.extend(self.cells.get((cx, cy), ()))
        return np.unique(np.array(out, dtype=np.int64))


# ---------------------------------------------------------------- relief
class Ground:
    """Altitude du sol autour d'une caméra (m, relative au sol de la caméra), interpolée."""

    def __init__(self, z=None, zero=0.0):
        self.z = None if z is None else np.asarray(z, dtype=np.float64) - zero

    def __call__(self, x, y):
        x, y = np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)
        if self.z is None:
            return np.zeros(np.broadcast(x, y).shape)
        n = len(self.z)
        u, v = np.clip((x + HALF) / STEP, 0, n - 1.001), np.clip((y + HALF) / STEP, 0, n - 1.001)
        i, j = u.astype(int), v.astype(int)
        a, b, z = u - i, v - j, self.z
        return (z[j, i] * (1 - a) + z[j, i + 1] * a) * (1 - b) + (z[j + 1, i] * (1 - a) + z[j + 1, i + 1] * a) * b


def terrain_hidden(origin, ground):
    """Zones que le terrain lui-même cache (contrebas), en polygones."""
    if ground.z is None:
        return None
    import contourpy
    aa = np.radians(np.arange(0, 361, 1.0))
    rr = np.arange(1.0, R2 + 3, 1.0)
    X, Y = origin[0] + np.outer(np.sin(aa), rr), origin[1] + np.outer(np.cos(aa), rr)
    g = ground(X, Y)
    hor = np.maximum.accumulate((g - H_CAM) / rr, axis=1)
    hor = np.c_[np.full(len(aa), -np.inf), hor[:, :-1]]
    margin = np.clip(g + H_TGT - H_CAM - hor * rr, -5, 5)      # m au-dessus de la ligne d'horizon
    if margin.min() >= 0:
        return None
    polys, off = contourpy.contour_generator(X, Y, margin, fill_type="OuterOffset").filled(-10, 0)
    out = []
    for p, o in zip(polys, off):
        rings = [p[a:b] for a, b in zip(o[:-1], o[1:])]
        q = shapely.make_valid(Polygon(rings[0], [r for r in rings[1:] if len(r) >= 4]))
        out += [h for h in getattr(q, "geoms", [q]) if h.geom_type == "Polygon" and h.area > 10]
    return unary_union(out) if out else None


# ---------------------------------------------------------------- géométrie
def seg_dist(pts, segs):
    """Distance de chaque point (n,2) à chaque segment (s,4) -> (n,s), et point le plus proche."""
    ax, ay = segs[:, 0][None], segs[:, 1][None]
    ex, ey = (segs[:, 2] - segs[:, 0])[None], (segs[:, 3] - segs[:, 1])[None]
    px, py = pts[:, 0][:, None], pts[:, 1][:, None]
    l2 = ex * ex + ey * ey
    u = np.clip(((px - ax) * ex + (py - ay) * ey) / np.where(l2 > 0, l2, 1), 0, 1)
    qx, qy = ax + u * ex, ay + u * ey
    return np.hypot(px - qx, py - qy), qx, qy


def inside_any(pts, segs, bid):
    """Chaque point est-il à l'intérieur d'un bâtiment ? (parité des croisements, par bâtiment)"""
    if not len(segs):
        return np.zeros(len(pts), dtype=bool)
    order = np.argsort(bid, kind="stable")
    s, b = segs[order], bid[order]
    starts = np.flatnonzero(np.r_[True, b[1:] != b[:-1]])
    ax, ay, bx, by = (s[:, k][None] for k in range(4))
    px, py = pts[:, 0][:, None], pts[:, 1][:, None]
    dy = by - ay
    with np.errstate(divide="ignore", invalid="ignore"):
        xi = (bx - ax) * (py - ay) / np.where(dy != 0, dy, 1) + ax
    cross = ((ay > py) != (by > py)) & (px < xi)
    return (np.add.reduceat(cross.astype(np.int32), starts, axis=1) % 2 == 1).any(axis=1)


def bridge_gaps(segs, bid, r, top):
    """Segments refermant les interstices < GAP entre bâtiments différents (rayon r autour de 0,0),
    et leur hauteur : celle du plus bas des deux bâtiments."""
    if not len(segs):
        return np.zeros((0, 4)), np.zeros(0)
    v = np.vstack([segs[:, :2], segs[:, 2:]])
    vb = np.r_[bid, bid]
    vt = np.r_[top, top]
    keep = np.hypot(v[:, 0], v[:, 1]) <= r
    v, vb, vt = v[keep], vb[keep], vt[keep]
    if not len(v):
        return np.zeros((0, 4)), np.zeros(0)
    _, first = np.unique(np.round(v, 2) + vb[:, None] * 1e-7, axis=0, return_index=True)
    v, vb, vt = v[first], vb[first], vt[first]
    out, ht = [], []
    for k in range(0, len(v), 256):
        d, qx, qy = seg_dist(v[k:k + 256], segs)
        d = np.where(vb[k:k + 256, None] == bid[None], np.inf, d)
        j = d.argmin(axis=1)
        i = np.arange(len(j))
        dm = d[i, j]
        ok = (dm > 1e-3) & (dm < GAP)
        if ok.any():
            out.append(np.c_[v[k:k + 256][ok], qx[i, j][ok], qy[i, j][ok]])
            ht.append(np.minimum(vt[k:k + 256][ok], top[j[ok]]))
    return (np.vstack(out), np.concatenate(ht)) if out else (np.zeros((0, 4)), np.zeros(0))


def cast(origin, angs, segs, rmax):
    """Distance au premier mur pour chaque azimut (0 = nord, sens horaire)."""
    t_out = np.full(len(angs), rmax)
    if not len(segs):
        return t_out
    ax, ay = (segs[:, 0] - origin[0])[None], (segs[:, 1] - origin[1])[None]
    ex, ey = (segs[:, 2] - segs[:, 0])[None], (segs[:, 3] - segs[:, 1])[None]
    for k in range(0, len(angs), 512):
        a = angs[k:k + 512]
        dx, dy = np.sin(a)[:, None], np.cos(a)[:, None]
        den = dx * ey - dy * ex
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (ax * ey - ay * ex) / den
            u = (ax * dy - ay * dx) / den
        ok = (np.abs(den) > 1e-12) & (t > 1e-6) & (u >= -1e-9) & (u <= 1 + 1e-9)
        t_out[k:k + 512] = np.minimum(np.where(ok, t, rmax).min(axis=1), rmax)
    return t_out


def road_factor(pts, roads):
    """1 sur la chaussée ou le trottoir, puis décroît : une caméra de voie publique n'est pas au
    fond d'une cour."""
    if roads is None or not len(roads):
        return np.ones(len(pts))
    d = seg_dist(pts, roads)[0].min(axis=1)
    return np.exp(-np.maximum(d - 8, 0) / 5)


def find_origin(segs, bid, roads=None):
    """Point libre proche du point officiel (0,0) : hors bâtiment, à CLEAR m des façades, côté rue."""
    if not len(segs):
        return (0.0, 0.0), 0.0

    def valid(pts, clr):
        d, _, _ = seg_dist(pts, segs)
        dmin = d.min(axis=1)
        return (dmin >= clr) & ~inside_any(pts, segs, bid)

    if valid(np.zeros((1, 2)), CLEAR)[0]:
        return (0.0, 0.0), 0.0
    rr = np.arange(0.5, 40.01, 0.5)
    aa = np.arange(48) * TWO_PI / 48
    pts = np.c_[np.outer(rr, np.sin(aa)).ravel(), np.outer(rr, np.cos(aa)).ravel()]
    rad = np.repeat(rr, len(aa))
    coarse = np.arange(0, TWO_PI, math.radians(5))
    near = segs[seg_dist(np.zeros((1, 2)), segs)[0][0] <= R2 + 45]
    road = road_factor(pts, roads)
    for clr in (CLEAR, 1.0, 0.4):
        ok = valid(pts, clr)
        if not ok.any():
            continue
        best = rad[ok].min()
        # Le point libre le plus proche peut être une cour intérieure : on compare les points
        # libres jusqu'à 15 m plus loin, selon la distance, la vue et la présence d'une rue.
        cand = np.flatnonzero(ok & (rad <= best + 15))
        pre = road[cand] / (1 + (rad[cand] - best) / 6)
        cand = cand[np.argsort(-pre, kind="stable")[:120]]
        score = [area_of(coarse, cast(pts[i], coarse, near, R2)) * road[i] / (1 + (rad[i] - best) / 6) for i in cand]
        i = cand[int(np.argmax(score))]
        return (float(pts[i, 0]), float(pts[i, 1])), float(rad[i])
    return (0.0, 0.0), -1.0


def remove_slits(angs, t):
    """Supprime les échappées étroites : un saut vers le loin suivi de près d'un retour."""
    t = t.copy()
    n = len(t)
    for _ in range(8):
        d = np.roll(t, -1) - t
        ups, downs = np.flatnonzero(d > JUMP), np.flatnonzero(d < -JUMP)
        if not len(ups) or not len(downs):
            break
        changed = False
        for u in ups:
            dn = downs[np.searchsorted(downs, u + 1) % len(downs)]
            e = (dn + 1) % n
            span = (angs[e] - angs[u]) % TWO_PI
            base = max(t[u], t[e])
            if span <= 0 or span * base >= SLIT:
                continue
            inner = np.arange(u + 1, u + 1 + ((dn - u) % n)) % n
            if not len(inner) or t[inner].min() <= base:
                continue
            w = ((angs[inner] - angs[u]) % TWO_PI) / span
            t[inner] = t[u] * (1 - w) + t[e] * w
            changed = True
        if not changed:
            break
    return t


def visibility(origin, segs, rmax=R2):
    """Polygone de visibilité : (azimuts triés, distances)."""
    o = np.asarray(origin, dtype=np.float64)
    if len(segs):
        d, _, _ = seg_dist(o[None], segs)
        segs = segs[d[0] <= rmax]
    angs = [np.arange(0, TWO_PI, SWEEP)]
    if len(segs):
        v = np.vstack([segs[:, :2], segs[:, 2:]]) - o
        v = v[np.hypot(v[:, 0], v[:, 1]) <= rmax]
        a = np.arctan2(v[:, 0], v[:, 1])
        angs += [a - EPS, a + EPS]
    angs = np.unique(np.mod(np.concatenate(angs), TWO_PI))
    return angs, cast(o, angs, segs, rmax)


def area_of(angs, t):
    da = np.diff(np.r_[angs, angs[0] + TWO_PI])
    return float(0.5 * np.sum(t * np.roll(t, -1) * np.sin(da)))


def simplify(pts, tol=TOL):
    """Douglas-Peucker sur un anneau fermé (pts sans point de fermeture). Retourne les indices gardés."""
    n = len(pts)
    if n <= 4:
        return list(range(n))
    keep = np.zeros(n + 1, dtype=bool)
    ring = np.vstack([pts, pts[:1]])
    far = int(np.hypot(*(pts - pts[0]).T).argmax())
    keep[[0, far, n]] = True
    stack = [(0, far), (far, n)]
    while stack:
        i, j = stack.pop()
        if j - i < 2:
            continue
        a, b = ring[i], ring[j]
        e = b - a
        l = math.hypot(e[0], e[1])
        q = ring[i + 1:j] - a
        if l < 1e-9:
            d = np.hypot(q[:, 0], q[:, 1])
        else:
            u = np.clip((q @ e) / (l * l), 0, 1)
            d = np.hypot(q[:, 0] - u * e[0], q[:, 1] - u * e[1])
        k = int(d.argmax())
        if d[k] > tol:
            m = i + 1 + k
            keep[m] = True
            stack += [(i, m), (m, j)]
    return [int(i) for i in np.flatnonzero(keep[:n])]


def better_vantage(origin, segs, bid, walls, roads=None, radius=25.0):
    """Emplacement seulement approximatif et enclavé : meilleur point libre à moins de radius m."""
    rr = np.arange(1.0, radius + 0.01, 1.0)
    aa = np.arange(32) * TWO_PI / 32
    pts = np.c_[np.outer(rr, np.sin(aa)).ravel() + origin[0], np.outer(rr, np.cos(aa)).ravel() + origin[1]]
    d, _, _ = seg_dist(pts, segs)
    ok = (d.min(axis=1) >= CLEAR) & ~inside_any(pts, segs, bid)
    coarse = np.arange(0, TWO_PI, math.radians(5))
    here = area_of(coarse, cast(np.asarray(origin), coarse, walls, R2)) * road_factor(np.array([origin]), roads)[0]
    best, where = here, origin
    road = road_factor(pts, roads) / (1 + np.repeat(rr, len(aa)) / 15)
    for p, w in zip(pts[ok], road[ok]):
        a = area_of(coarse, cast(p, coarse, walls, R2)) * w
        if a > best:
            best, where = a, (float(p[0]), float(p[1]))
    return where if best > 2 * here else origin


def shadow_ends(o, pts, top, ground):
    """Pour des sommets d'obstacle (n,2) d'altitude top : distance où le sol redevient visible."""
    v = pts - o
    d = np.maximum(np.hypot(v[:, 0], v[:, 1]), 1e-6)
    slope = (top - H_CAM) / d
    if ground.z is None:
        with np.errstate(divide="ignore"):
            r = np.where(top < H_CAM, d * (H_CAM - H_TGT) / np.maximum(H_CAM - top, 1e-9), np.inf)
        return d, np.clip(r, d, R2 + 5)
    q = np.linspace(0, 1, 120)[None]
    far = np.maximum(R2 + 5, d + 1)
    rr = d[:, None] + (far - d)[:, None] * q
    u = v / d[:, None]
    m = ground(o[0] + u[:, :1] * rr, o[1] + u[:, 1:] * rr) + H_TGT - (H_CAM + slope[:, None] * rr)
    vis = m >= 0
    k = np.where(vis.any(axis=1), vis.argmax(axis=1), q.size - 1)
    i, p = np.arange(len(d)), np.maximum(k - 1, 0)
    m0, m1 = m[i, p], m[i, k]
    w = np.where((k > 0) & (m1 > m0), np.clip(-m0 / np.where(m1 > m0, m1 - m0, 1), 0, 1), 1.0)
    return d, np.where(k == 0, d, rr[i, p] + (rr[i, k] - rr[i, p]) * w)


def low_shadows(origin, segs, bid, top, wsegs, wtop, ground):
    """Zones cachées par les obstacles bas : leur emprise et leur ombre portée sur le terrain."""
    o = np.asarray(origin, dtype=np.float64)
    parts = []

    def quads(sg, tt):
        if not len(sg):
            return
        k = seg_dist(o[None], sg)[0][0] <= R2
        sg, tt = sg[k], tt[k]
        if not len(sg):
            return
        # tronçons d'au plus 4 m : la longueur de l'ombre varie avec le terrain
        n = np.maximum(1, np.ceil(np.hypot(sg[:, 2] - sg[:, 0], sg[:, 3] - sg[:, 1]) / 4)).astype(int)
        own = np.repeat(np.arange(len(sg)), n)
        j = np.arange(len(own)) - np.repeat(np.cumsum(n) - n, n)
        u0, u1 = (j / n[own])[:, None], ((j + 1) / n[own])[:, None]
        p, e = sg[own, :2], sg[own, 2:] - sg[own, :2]
        a, b, tt = p + u0 * e, p + u1 * e, tt[own]
        da, ea = shadow_ends(o, a, tt, ground)
        db, eb = shadow_ends(o, b, tt, ground)
        q = shapely.polygons(np.stack([a, b, o + (b - o) * (eb / db)[:, None], o + (a - o) * (ea / da)[:, None]], axis=1))
        parts.extend(g for g in shapely.make_valid(q) if g.area > 1e-4)

    low = top < H_TALL
    quads(segs[low], top[low])
    for i in np.unique(bid[low]):
        m = bid == i
        sg = segs[m]
        for pg in polygonize(shapely.linestrings(sg.reshape(-1, 2, 2))):
            rp = pg.representative_point()
            if inside_any(np.array([[rp.x, rp.y]]), sg, bid[m])[0]:
                parts.append(pg)
    if wsegs is not None and len(wsegs):
        lw = wtop < H_TALL
        quads(wsegs[lw], wtop[lw])
    hid = terrain_hidden(origin, ground)
    if hid is not None:
        parts.append(hid)
    return unary_union(parts) if parts else None


def clean(g, ref=None):
    """Supprime les lambeaux étroits, garde des polygones valides."""
    if not g.is_valid:
        g = g.buffer(0)
    o = g.buffer(-OPEN, join_style="mitre").buffer(OPEN, join_style="mitre").intersection(g)
    polys = [p for p in getattr(o, "geoms", [o]) if p.geom_type == "Polygon" and p.area >= 4.0]
    return shapely.MultiPolygon(polys)


def building_tops(segs, bid, h, ground):
    """Altitude du sommet de chaque bâtiment : sol moyen à son pied + hauteur."""
    if not len(segs):
        return np.zeros(0)
    _, inv = np.unique(bid, return_inverse=True)
    g = ground((segs[:, 0] + segs[:, 2]) / 2, (segs[:, 1] + segs[:, 3]) / 2)
    return (np.bincount(inv, g) / np.bincount(inv))[inv] + h


def compute(lon, lat, lsegs, lbid, approx=False, lh=None, wsegs=None, whs=None, z=None, roads=None, deck=None, zdeck=None):
    """lsegs : segments en mètres autour du point officiel ; z : altitudes du sol (grille STEP) ;
    deck : altitude de la dalle qui porte la caméra, zdeck : grille du sol, dalle comprise. Retourne un dict de résultats."""
    if lh is None:
        lh = np.full(len(lsegs), np.inf)
    if wsegs is None:
        wsegs, whs = np.zeros((0, 4)), np.zeros(0)
    ground = Ground(z)
    if deck is not None:
        # la dalle est le sol : les bâtiments dont le toit est la dalle ne sont pas des obstacles
        up = np.abs(building_tops(lsegs, lbid, lh, ground) - deck) > 1.5
        if zdeck is not None:
            # même hauteur moyenne mais toit en pente ou en dents de scie : c'est un bâtiment, pas la dalle
            g = np.arange(-HALF, HALF + STEP / 2, STEP)
            grid = np.c_[np.tile(g, len(g)), np.repeat(g, len(g))]
            for b in np.unique(lbid[~up]):
                m = lbid == b
                q = lsegs[m].reshape(-1, 2)
                k = np.flatnonzero(((grid >= q.min(axis=0)) & (grid <= q.max(axis=0))).all(axis=1))
                k = k[inside_any(grid[k], lsegs[m], lbid[m])] if len(k) else k
                if len(k) and (zdeck.ravel()[k] == deck).mean() < 0.6:
                    up |= m
        lsegs, lbid, lh = lsegs[up], lbid[up], lh[up]
    origin, moved = find_origin(lsegs, lbid, roads)
    walls0 = lsegs[lh >= H_TALL]
    if approx and len(lsegs):
        coarse = np.arange(0, TWO_PI, math.radians(5))
        off = roads is not None and len(roads) and road_factor(np.array([origin]), roads)[0] < 0.4
        if off or area_of(coarse, cast(np.asarray(origin), coarse, walls0, R2)) < 4000:
            new = better_vantage(origin, lsegs, lbid, walls0, roads)
            if new != origin:
                origin, moved = new, max(moved, math.hypot(new[0], new[1]))
    if z is not None:
        zero = float(ground(*origin)) if deck is None else deck
        ground = Ground(z, zero)
    top = building_tops(lsegs, lbid, lh, ground)
    if deck is not None:
        ground = Ground(np.maximum(z, zero) if zdeck is None else zdeck, zero)
    wtop = whs + ground((wsegs[:, 0] + wsegs[:, 2]) / 2, (wsegs[:, 1] + wsegs[:, 3]) / 2)
    br, brt = bridge_gaps(lsegs, lbid, R2 + 5, top)
    ws2, wt2 = np.vstack([wsegs, br]), np.r_[wtop, brt]
    tall = top >= H_TALL
    walls = np.vstack([lsegs[tall], ws2[wt2 >= H_TALL]])
    angs, raw = visibility(origin, walls)
    t = remove_slits(angs, raw)
    star = Polygon(np.c_[origin[0] + np.sin(angs) * t, origin[1] + np.cos(angs) * t])
    if not star.is_valid:
        star = star.buffer(0)
    sh = low_shadows(origin, lsegs, lbid, top, ws2, wt2, ground)
    geom = clean(star.difference(sh) if sh is not None else star)
    near = clean(geom.intersection(Point(origin).buffer(R1, 48)))
    return {"origin": origin, "moved": moved, "angs": angs, "t": t, "raw": raw, "area": float(geom.area),
            "raw_area": area_of(angs, raw), "star_area": float(star.area), "walls": walls, "bridges": len(br),
            "geom": geom, "near": near, "low": (lsegs[~tall], lbid[~tall], top[~tall]), "blds": (lsegs[tall], lbid[tall]), "lwalls": (ws2, wt2),
            "ground": ground}


def _rings(g, origin):
    out = []
    g = g.simplify(TOL, preserve_topology=True)
    for p in getattr(g, "geoms", [g]):
        if p.is_empty or p.geom_type != "Polygon":
            continue
        poly = []
        for ring in [p.exterior, *p.interiors]:
            xy = np.round((np.asarray(ring.coords)[:-1] - origin) * 10).astype(int)
            keep = np.r_[True, (np.diff(xy, axis=0) != 0).any(axis=1)]
            xy = xy[keep]
            if len(xy) >= 3:
                poly.append(xy.ravel().tolist())
        if poly:
            out.append(poly)
    return out


def encode(res):
    """[dx, dy (dm), aire (m²), zone de détection, zone d'identification] ;
    une zone = liste de polygones, un polygone = liste d'anneaux (contour puis trous),
    un anneau = x1, y1, x2, y2… en décimètres autour de la caméra."""
    o = np.asarray(res["origin"])
    return [round(res["origin"][0] * 10), round(res["origin"][1] * 10), round(res["area"]),
            _rings(res["geom"], o), _rings(res["near"], o)]


def local_segments(c, segs, bid, grid, r=R2 + 45, hs=None):
    """Murs autour d'une caméra, en mètres. Un bâtiment touché est pris en entier
    (sinon le test « dans un bâtiment » serait faux pour les très grands bâtiments)."""
    k = kx(c["la"])

    def loc(s):
        return np.c_[(s[:, 0] - c["lo"]) * k, (s[:, 1] - c["la"]) * KY, (s[:, 2] - c["lo"]) * k, (s[:, 3] - c["la"]) * KY]

    idx = grid.near(c["lo"], c["la"], r)
    if not len(idx):
        e = (np.zeros((0, 4)), np.zeros(0, dtype=np.int64))
        return e + (np.zeros(0),) if hs is not None else e
    d, _, _ = seg_dist(np.zeros((1, 2)), loc(segs[idx]))
    ids = np.unique(bid[idx][d[0] <= r])
    lo, hi = np.searchsorted(bid, ids, "left"), np.searchsorted(bid, ids, "right")
    full = np.concatenate([np.arange(a, b) for a, b in zip(lo, hi)]) if len(ids) else np.zeros(0, dtype=np.int64)
    out = (loc(segs[full]), bid[full])
    return out + (hs[full],) if hs is not None else out


def local_walls(c, wsegs, whs, wgrid, r=R2 + 5):
    if wgrid is None:
        return None, None
    idx = wgrid.near(c["lo"], c["la"], r)
    if not len(idx):
        return np.zeros((0, 4)), np.zeros(0)
    k = kx(c["la"])
    s = wsegs[idx]
    return np.c_[(s[:, 0] - c["lo"]) * k, (s[:, 1] - c["la"]) * KY, (s[:, 2] - c["lo"]) * k, (s[:, 3] - c["la"]) * KY], whs[idx]


def load_cameras(path):
    s = open(path, encoding="utf-8").read()
    return json.loads(s[s.index("["):s.rindex("]") + 1])


def deck_level(c, relief):
    """Altitude de la dalle piétonne qui porte la caméra ; None si la caméra est au sol."""
    if not DECK.search(c["n"]):
        return None
    g = np.arange(-12, 12.1, 1.0)
    X, Y = np.meshgrid(g, g)
    m = np.hypot(X, Y) <= 12
    lo, la = c["lo"] + X[m] / kx(c["la"]), c["la"] + Y[m] / KY
    h, z = relief.pixels("mnh", lo, la), relief.pixels("mnt", lo, la)
    on = (h >= 3) & (h <= 10)
    if on.mean() < 0.25:
        return None
    return float(np.median((h + z)[on]))


class Data:
    """Toutes les sources, et la découpe autour d'une caméra."""

    VERSION = 2                     # à augmenter si la lecture des sources change

    def __init__(self, bld, walls=None, heights=None, relief=None):
        import pickle
        sig = [self.VERSION, H_MIN, relief] + [(f, os.path.getsize(f), os.path.getmtime(f)) for f in (bld, walls, heights) if f]
        path = bld + ".cache"
        if os.path.exists(path):
            with open(path, "rb") as f:       # fichier écrit par ce script, à côté des sources
                if pickle.load(f) == sig:
                    self.__dict__ = pickle.load(f)
                    return
        self.read(bld, walls, heights, relief)
        if self.relief is not None:
            self.relief.cache.clear()
        with open(path, "wb") as f:
            pickle.dump(sig, f)
            pickle.dump(self.__dict__, f, protocol=4)

    def read(self, bld, walls, heights, relief):
        if relief:
            from relief import Relief
            self.relief = Relief(relief)
            self.rgrid = Grid(self.relief.roads)
        else:
            self.relief = None
        self.segs, self.bid, self.hs = load_buildings(bld, with_heights=True, heights_path=heights, relief=self.relief)
        self.grid = Grid(self.segs)
        self.wsegs = self.whs = self.wgrid = None
        if walls:
            self.wsegs, self.whs = load_walls(walls, self.relief)
            self.wgrid = Grid(self.wsegs)

    def args(self, c):
        """Arguments de compute() pour une caméra."""
        ls, lb, lh = local_segments(c, self.segs, self.bid, self.grid, hs=self.hs)
        lw, lwh = local_walls(c, self.wsegs, self.whs, self.wgrid)
        z = roads = deck = zdeck = None
        if self.relief is not None:
            z = self.relief.patch(c["lo"], c["la"], kx(c["la"]), KY, HALF, STEP)
            roads, _ = local_walls(c, self.relief.roads, np.zeros(len(self.relief.roads)), self.rgrid, r=60)
            deck = deck_level(c, self.relief)
            if deck is not None:
                g = np.arange(-HALF, HALF + STEP / 2, STEP)
                X, Y = np.meshgrid(g, g)
                top = z + np.nan_to_num(self.relief.pixels("mnh", c["lo"] + X / kx(c["la"]), c["la"] + Y / KY))
                flat = np.abs(top - deck) <= 1.5
                # une dalle est large : les bandes étroites à la même hauteur sont des toits
                from scipy.ndimage import binary_opening
                n = int(round(5.0 / STEP))
                flat = binary_opening(flat, np.hypot(*np.ogrid[-n:n + 1, -n:n + 1]) <= n)
                zdeck = np.where(flat, deck, z)
        return dict(lon=c["lo"], lat=c["la"], lsegs=ls, lbid=lb, approx=bool(c.get("ap")), lh=lh, wsegs=lw, whs=lwh,
                    z=z, roads=roads, deck=deck, zdeck=zdeck)


def _job(a):
    r = compute(**a)
    return encode(r), r["moved"], r["area"], r["raw_area"], r["star_area"]


def main():
    cams_path, bld_path, out_path = sys.argv[1:4]
    everyone = load_cameras(cams_path)
    cams = [c for c in everyone if not c.get("nz")]     # nz : hors du terrain téléchargé, ou caméra non fixe
    data = Data(bld_path, *sys.argv[4:7])
    print("murs de bâtiments:", len(data.segs), "| bâtiments:", len(np.unique(data.bid)))
    rows, moved, areas, raws, stars, decks = [], [], [], [], [], 0

    def jobs():
        nonlocal decks
        for c in cams:
            a = data.args(c)
            decks += a["deck"] is not None
            yield a

    with ProcessPoolExecutor(max(1, min(12, (os.cpu_count() or 2) - 3))) as ex:
        for n, (row, m, a, r, st) in enumerate(ex.map(_job, jobs(), chunksize=4)):
            rows.append(row)
            moved.append(m)
            areas.append(a)
            raws.append(r)
            stars.append(st)
            if n % 200 == 0:
                print(n, "/", len(cams), flush=True)
    areas, moved = np.array(areas), np.array(moved)
    npts = [sum(len(r) // 2 for z in row[3:] for p in z for r in p) for row in rows]
    print("surface retirée par le filtre des échappées étroites: %.2f %%" % (100 * (1 - sum(stars) / max(1, sum(raws)))))
    print("surface retirée par les obstacles bas, le relief et le nettoyage: %.2f %%" % (100 * (1 - areas.sum() / max(1, sum(stars)))))
    print("caméras:", len(cams), "| replacées hors façade:", int((moved > 0).sum()), "| sans point libre:", int((moved < 0).sum()),
          "| sur dalle:", decks)
    print("aire visible (m²) médiane:", int(np.median(areas)), "| min:", int(areas.min()), "| max:", int(areas.max()))
    print("points par caméra, médiane:", int(np.median(npts)), "| total:", sum(npts))
    done = iter(rows)
    rows = [[0, 0, 0, [], []] if c.get("nz") else next(done) for c in everyone]      # même ordre que cameras.js
    print("sans zone (nz):", len(everyone) - len(cams))
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("window.FOV=" + json.dumps({"v": 2, "r1": R1, "r2": R2, "h": H_CAM, "n": len(rows), "d": rows}, separators=(",", ":")) + ";\n")


if __name__ == "__main__":
    import build_fov                # le cache doit pouvoir être relu par test_fov.py
    build_fov.main()
