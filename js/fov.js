// Géométrie des champs de vision précalculés (data/fov.js, produit par tools/build_fov.py).
// Chaque caméra : [dx, dy (dm), aire (m²), zone de détection, zone d'identification].
// Une zone = liste de polygones ; un polygone = liste d'anneaux (contour puis trous) ;
// un anneau = x1, y1, x2, y2… en décimètres autour de la caméra.
(function (root) {
  'use strict';

  function zone(z, ox, oy) {
    return z.map(function (poly) {
      return poly.map(function (flat) {
        var ring = [];
        for (var k = 0; k + 1 < flat.length; k += 2) ring.push([ox + flat[k] / 10, oy + flat[k + 1] / 10]);
        return ring;
      });
    });
  }

  // ligne encodée -> { ox, oy, area, det, id } ; anneaux en mètres autour du point officiel
  function decode(row) {
    var ox = row[0] / 10, oy = row[1] / 10;
    return { ox: ox, oy: oy, area: row[2], det: zone(row[3], ox, oy), id: zone(row[4], ox, oy) };
  }

  function inRing(pts, x, y) {
    var inside = false;
    for (var a = 0, b = pts.length - 1; a < pts.length; b = a++) {
      if ((pts[a][1] > y) !== (pts[b][1] > y) &&
          x < (pts[b][0] - pts[a][0]) * (y - pts[a][1]) / (pts[b][1] - pts[a][1]) + pts[a][0]) inside = !inside;
    }
    return inside;
  }

  // point dans une zone : dans un contour et dans aucun de ses trous
  function inZone(polys, x, y) {
    for (var i = 0; i < polys.length; i++) {
      var p = polys[i];
      if (!inRing(p[0], x, y)) continue;
      var hole = false;
      for (var j = 1; j < p.length && !hole; j++) hole = inRing(p[j], x, y);
      if (!hole) return true;
    }
    return false;
  }

  function ringArea(r) {
    var s = 0;
    for (var a = 0, b = r.length - 1; a < r.length; b = a++) s += r[b][0] * r[a][1] - r[a][0] * r[b][1];
    return Math.abs(s) / 2;
  }

  function zoneArea(polys) {
    var s = 0;
    polys.forEach(function (p) { p.forEach(function (r, j) { s += (j ? -1 : 1) * ringArea(r); }); });
    return s;
  }

  var api = { decode: decode, inRing: inRing, inZone: inZone, zoneArea: zoneArea };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FovGeom = api;
})(typeof window !== 'undefined' ? window : this);
