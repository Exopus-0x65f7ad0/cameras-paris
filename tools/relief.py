"""Lecture du relief et des hauteurs laser téléchargés par fetch_relief.py."""
import json
import math
import os

import numpy as np
import shapely

from fetch_relief import DX, DY, SIZE, S, W


class Relief:
    def __init__(self, folder):
        self.folder, self.cache = folder, {}
        self.bridges, self.bz = [], []
        for r in json.load(open(os.path.join(folder, "ponts.json"))):
            a = np.array(r, dtype=np.float64).reshape(-1, 3)
            if len(a) >= 4 and (a[:, 2] > -50).all():
                self.bridges.append(shapely.make_valid(shapely.polygons(a[:, :2])))
                self.bz.append(a[:-1])
        self.roads = []
        for r in json.load(open(os.path.join(folder, "routes.json"))):
            a = np.array(r, dtype=np.float64).reshape(-1, 2)
            self.roads.append(np.c_[a[:-1], a[1:]])
        self.roads = np.vstack(self.roads) if self.roads else np.zeros((0, 4))
        self.bbox = np.array([b.bounds for b in self.bridges]).reshape(-1, 4)       # parfois aucun pont

    def _tile(self, kind, i, j):
        k = (kind, i, j)
        if k not in self.cache:
            p = os.path.join(self.folder, f"{kind}_{i}_{j}.npy")
            self.cache[k] = np.load(p, mmap_mode="r") if os.path.exists(p) else None
        return self.cache[k]

    def pixels(self, kind, lon, lat):
        """Valeur (m) du pixel contenant chaque point ; nan si non couvert."""
        n = SIZE[kind]
        lon, lat = np.asarray(lon, dtype=np.float64), np.asarray(lat, dtype=np.float64)
        u, v = (lon - W) / DX, (lat - S) / DY
        i, j = np.floor(u).astype(int), np.floor(v).astype(int)
        out = np.full(lon.shape, np.nan)
        for key in np.unique(np.c_[i.ravel(), j.ravel()], axis=0):
            t = self._tile(kind, int(key[0]), int(key[1]))
            if t is None:
                continue
            m = (i == key[0]) & (j == key[1])
            x = np.minimum(((u[m] - key[0]) * n).astype(int), n - 1)
            y = np.minimum(((v[m] - key[1]) * n).astype(int), n - 1)
            z = t[y, x].astype(np.float64)
            out[m] = np.where(z == -32768, np.nan, z / 100)
        return out

    def patch(self, lon, lat, kx, ky, half, step):
        """Altitude du sol sur une grille métrique centrée sur (lon, lat), tabliers de pont compris."""
        g = np.arange(-half, half + step / 2, step)
        X, Y = np.meshgrid(g, g)
        LO, LA = lon + X / kx, lat + Y / ky
        z = self.pixels("mnt", LO, LA)
        if np.isnan(z).any():
            z = np.where(np.isnan(z), np.nanmedian(z) if (~np.isnan(z)).any() else 0.0, z)
        q = self.bbox
        for b in np.flatnonzero((q[:, 0] < LO.max()) & (q[:, 2] > LO.min()) & (q[:, 1] < LA.max()) & (q[:, 3] > LA.min())):
            m = shapely.contains_xy(self.bridges[b], LO, LA)
            if not m.any():
                continue
            v = self.bz[b]                       # tablier : moyenne pondérée par la distance aux sommets
            d2 = ((LO[m][:, None] - v[None, :, 0]) * kx) ** 2 + ((LA[m][:, None] - v[None, :, 1]) * ky) ** 2
            w = 1 / (d2 + 4.0)
            z[m] = np.maximum(z[m], (w * v[None, :, 2]).sum(axis=1) / w.sum(axis=1))
        return z
