// node tools/test_fov.js [data/fov.js [data/cameras.js [data/nouvelles.js]]]
// tests de js/fov.js (décodage des zones, point dans une zone), puis des données : une zone par caméra, dans le même ordre
const G = require('../js/fov.js');
let fails = 0;
const check = (name, ok, detail = '') => { console.log(ok ? 'ok   ' : 'ECHEC', name, detail); if (!ok) fails++; };

// carré de 20 m troué d'un carré de 4 m, plus un îlot séparé ; caméra décalée de (1 m, -2 m)
const row = [10, -20, 384 + 25,
  [[[-100, -100, 100, -100, 100, 100, -100, 100], [-20, -20, 20, -20, 20, 20, -20, 20]], [[300, 0, 350, 0, 350, 50, 300, 50]]],
  [[[-50, -50, 50, -50, 50, 50, -50, 50]]]];
const v = G.decode(row);
check('décodage : origine et aire', v.ox === 1 && v.oy === -2 && v.area === 409);
check('décodage : anneaux en mètres autour du point officiel', v.det[0][0][0][0] === -9 && v.det[0][0][0][1] === -12 && v.det[1][0][2][0] === 36);
check('aire d\'une zone : contours moins trous', Math.abs(G.zoneArea(v.det) - 409) < 1e-9, String(G.zoneArea(v.det)));
check('point dans le contour', G.inZone(v.det, 1 + 6, -2 + 6));
check('point dans le trou : hors zone', !G.inZone(v.det, 1, -2));
check('point dans l\'îlot séparé', G.inZone(v.det, 1 + 32, -2 + 2));
check('point entre les deux morceaux : hors zone', !G.inZone(v.det, 1 + 20, -2));
check('zone d\'identification distincte', G.inZone(v.id, 1 + 4, -2) && !G.inZone(v.id, 1 + 8, -2));

if (process.argv[2]) {
  global.window = {};
  require(require('path').resolve(process.argv[2]));
  const F = window.FOV;
  const load = p => require(require('path').resolve(p));
  if (process.argv[3]) {
    load(process.argv[3]);
    const n = window.CAMERAS.length;
    check('une zone par caméra', F.n === n && F.d.length === n, `${F.n} annoncées, ${F.d.length} zones, ${n} caméras`);
  }
  if (process.argv[3]) {
    const bad = window.CAMERAS.filter((c, i) => !!c.nz === F.d[i][2] > 0).length;
    check('zone vide seulement pour les caméras marquées sans zone', bad === 0, String(bad));
  }
  if (process.argv[4]) {
    load(process.argv[4]);
    const added = window.CAMERAS_NEW.filter(c => !c.rep);
    check('caméras ajoutées : une zone, ou marquées sans zone', added.every(c => c.f ? !c.nz : c.nz), `${added.length} ajoutées`);
    F.d.push(...added.filter(c => c.f).map(c => c.f));      // contrôlées comme les autres
  }
  let badArea = 0, badNear = 0, far = 0, tot = 0, maxPts = 0, multi = 0, holes = 0, empty = 0, none = 0;
  for (const r of F.d) {
    const z = G.decode(r);
    const a = G.zoneArea(z.det), n = G.zoneArea(z.id);
    if (Math.abs(a - z.area) > Math.max(80, z.area * 0.03)) badArea++;
    if (n > a + 1 || n > Math.PI * F.r1 * F.r1 + 1) badNear++;
    if (!z.det.length && !(r[2] === 0 && r[3].length === 0 && r[4].length === 0 && none++ >= 0)) empty++;
    if (z.det.length > 1) multi++;
    let pts = 0;
    for (const zone of [z.det, z.id]) for (const p of zone) {
      if (p.length > 1 && zone === z.det) holes++;
      for (const ring of p) {
        pts += ring.length;
        for (const q of ring) if (Math.hypot(q[0] - z.ox, q[1] - z.oy) > (zone === z.det ? F.r2 : F.r1) + 0.2) far++;
      }
    }
    // tout point de la zone d'identification est dans la zone de détection
    for (const p of z.id) {
      const c = p[0].reduce((s, q) => [s[0] + q[0] / p[0].length, s[1] + q[1] / p[0].length], [0, 0]);
      if (G.inZone(z.id, c[0], c[1]) && !G.inZone(z.det, c[0], c[1])) badNear++;
    }
    tot += pts; maxPts = Math.max(maxPts, pts);
  }
  check(`${F.d.length} caméras : aire des polygones = aire annoncée`, badArea === 0, `${badArea} écarts`);
  check('zone d\'identification incluse dans la zone de détection et dans le disque', badNear === 0, String(badNear));
  check('aucun point au-delà de la portée', far === 0, String(far));
  check('aucune caméra sans zone', empty === 0, String(empty));
  console.log(`zones non calculées : ${none}`); console.log(`points : ${tot} au total, max ${maxPts} par caméra ; ${multi} zones en plusieurs morceaux, ${holes} polygones troués`);
}
console.log(`\n${fails} échec(s)`);
process.exit(fails ? 1 : 0);
