(() => {
  'use strict';

  const cams = window.CAMERAS || [];
  // arrêtés trouvés par la mise à jour quotidienne : à la suite, car les champs de vision suivent l'ordre de la base
  const nBase = cams.length;
  (window.CAMERAS_NEW || []).forEach(c => {
    const old = c.rep && cams.find(x => x.id === c.rep);
    if (old) Object.assign(old, { id: c.id, e: c.e, pv: c.pv });   // autorisation renouvelée
    else if (!c.rep) cams.push(c);
  });
  // une autorisation temporaire dont la date de fin est passée n'est plus active
  const today = new Date().toLocaleDateString('sv-SE');
  cams.forEach(c => { if (c.c === 'tmp' && c.e < today) c.c = 'ret'; });
  const totals = {};
  cams.forEach(c => { totals[c.c] = (totals[c.c] || 0) + 1; });
  const CATS = [
    { id: 'vv', label: 'Vidéo-verbalisation', long: 'Vidéo-verbalisation · PVPP' },
    { id: 'pvpp', label: 'Police', long: 'Préfecture de police · PVPP' },
    { id: 'tmp', label: 'Temporaires', long: 'Caméra temporaire · Préfecture de police' },
    { id: 'hp', label: 'Hors Paris', long: 'Hors de Paris · Préfecture de police' },
    { id: 'ret', label: 'Retirées', long: 'Retirée ou autorisation finie' },
  ].filter(c => totals[c.id]);
  const CAT = Object.fromEntries(CATS.map(c => [c.id, c]));
  const TOWNS = { 91170: 'Viry-Châtillon', 92100: 'Boulogne-Billancourt', 93170: 'Bagnolet', 93200: 'Saint-Denis', 93: 'Seine-Saint-Denis (autoroute A1)' };
  const STYLES = {
    light: 'https://tiles.openfreemap.org/styles/positron',
    dark: 'https://tiles.openfreemap.org/styles/dark',
  };
  const PARIS = [2.3488, 48.8566];
  const BOUNDS = [[1.95, 48.62], [2.75, 49.08]];   // zone des caméras ; les radars couvrent toute la France
  const GEOCODER = 'https://data.geopf.fr/geocodage';

  const $ = id => document.getElementById(id);
  const fmt = n => n.toLocaleString('fr-FR');
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* navigation privée */ } },
  };

  const active = new Set(CATS.map(c => c.id));
  const shown = c => active.has(c.c);

  // ---------- Thème ----------
  const root = document.documentElement;
  let theme = store.get('theme') || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
  root.dataset.theme = theme;
  const css = name => getComputedStyle(root).getPropertyValue(name).trim();

  // ---------- Carte ----------
  const map = new maplibregl.Map({
    container: 'map',
    style: STYLES[theme],
    center: PARIS,
    zoom: 11.6,
    minZoom: 3,
    maxZoom: 19,
    attributionControl: false,
    hash: true,
    dragRotate: false,
    pitchWithRotate: false,
    touchPitch: false,
  });
  map.touchZoomRotate.disableRotation();
  map.addControl(new maplibregl.AttributionControl({ compact: true }), 'bottom-right');
  map.addControl(new maplibregl.ScaleControl({ maxWidth: 84, unit: 'metric' }), 'top-left');
  const foldAttribution = () => document.querySelector('.maplibregl-ctrl-attrib')?.classList.remove('maplibregl-compact-show');
  foldAttribution();
  map.once('load', foldAttribution);

  const geojson = () => ({
    type: 'FeatureCollection',
    features: cams.reduce((out, c, i) => {
      if (shown(c)) {
        out.push({ type: 'Feature', id: i, geometry: { type: 'Point', coordinates: [c.lo, c.la] }, properties: { i, c: c.c } });
      }
      return out;
    }, []),
  });

  let selected = -1;

  // ---------- Radars (liste officielle, data/radars.json, rechargée chaque jour par GitHub) ----------
  const RADAR = {
    ETF: 'Radar fixe', ETD: 'Radar discriminant (voitures et poids lourds)', ETT: 'Radar tourelle', ETFR: 'Radar de feu rouge',
    ETPN: 'Radar de passage à niveau', ETVM: 'Radar tronçon (vitesse moyenne)', ETU: 'Radar urbain',
  };
  let radars = [], sections = {}, radarDate = '', selRadar = -1;
  let radarsOn = store.get('radars') !== '0';
  // s : tronçon tracé, dont le logo se décale pour laisser voir le damier de fin
  const radarGeo = () => ({
    type: 'FeatureCollection',
    features: radarsOn ? radars.map((x, i) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [x.lo, x.la] }, properties: { i, t: x.t, v: x.v || 0, s: x.t === 'ETVM' && x.i in sections } })) : [],
  });
  // tronçons dont les deux bouts sont connus : trajet, début et fin
  const sectionGeo = () => {
    const f = [];
    if (radarsOn) radars.forEach((x, i) => {
      const s = x.t === 'ETVM' && sections[x.i];
      if (!s) return;
      const xy = s.p.map(p => [p[1], p[0]]);
      f.push({ type: 'Feature', geometry: { type: 'LineString', coordinates: xy }, properties: { i, z: 'line' } },
        { type: 'Feature', geometry: { type: 'Point', coordinates: xy[0] }, properties: { i, z: 'debut' } },
        { type: 'Feature', geometry: { type: 'Point', coordinates: xy[xy.length - 1] }, properties: { i, z: 'fin' } });
    });
    return { type: 'FeatureCollection', features: f };
  };

  // logos : dessins SVG convertis une fois en images, puis remis à chaque changement de thème
  const logos = {};
  function addLogos() {
    if (!map.getSource('radars')) return;
    for (const [k, img] of Object.entries(logos)) if (!map.hasImage(k)) map.addImage(k, img, { pixelRatio: 3 });
  }
  function loadLogo(name, svg) {
    if (name in logos) return;
    const img = new Image(96, 96);
    img.onload = () => { logos[name] = img; addLogos(); };
    img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
  }
  RadarIcons.types.forEach(t => loadLogo('radar-' + t, RadarIcons.radar(t)));
  Object.entries(RadarIcons.extra).forEach(([k, svg]) => loadLogo('radar-' + k, svg));

  function addLayers() {
    if (map.getSource('cams')) return;
    const dark = theme === 'dark';
    const halo = dark ? '#0e0f11' : '#ffffff';
    const colour = ['match', ['get', 'c'], ...CATS.flatMap(c => [c.id, css('--' + c.id)]), 'radar', css('--radar'), '#888'];

    map.addSource('cams', { type: 'geojson', data: geojson(), cluster: true, clusterRadius: 42, clusterMaxZoom: 12 });
    map.addSource('radars', { type: 'geojson', data: radarGeo(), cluster: true, clusterRadius: 38, clusterMaxZoom: 10 });
    map.addSource('sections', { type: 'geojson', data: sectionGeo(), lineMetrics: true });
    map.addSource('sel', { type: 'geojson', data: selFeature() });
    const empty = { type: 'FeatureCollection', features: [] };
    map.addSource('fov', { type: 'geojson', data: empty });
    map.addSource('sel-fov', { type: 'geojson', data: empty });
    map.addSource('me-acc', { type: 'geojson', data: accFeature() });
    fovKey = '';

    map.addLayer({ id: 'me-acc', type: 'fill', source: 'me-acc', paint: { 'fill-color': '#2f6bff', 'fill-opacity': 0.12 } });
    const zoneOp = (near, far) => ['match', ['get', 'z'], 'id', near, far];
    // Extrusions de hauteur nulle : l'opacité s'applique à la couche entière, donc les champs
    // qui se recouvrent forment une seule teinte unie (rue couverte / rue non couverte).
    const cover = (id, z, op) => map.addLayer({
      id, type: 'fill-extrusion', source: 'fov', minzoom: FOV_ZOOM, filter: ['==', ['get', 'z'], z],
      paint: { 'fill-extrusion-color': css('--vv'), 'fill-extrusion-height': 0, 'fill-extrusion-base': 0, 'fill-extrusion-vertical-gradient': false, 'fill-extrusion-opacity': op },
    });
    cover('fov-det', 'det', dark ? 0.22 : 0.17);
    cover('fov-id', 'id', dark ? 0.26 : 0.2);
    map.addLayer({ id: 'sel-fov-fill', type: 'fill', source: 'sel-fov', paint: { 'fill-color': colour, 'fill-opacity': zoneOp(0.34, 0.16) } });
    map.addLayer({ id: 'sel-fov-line', type: 'line', source: 'sel-fov', paint: { 'line-color': colour, 'line-width': ['match', ['get', 'z'], 'id', 1, 2], 'line-dasharray': [2, 1.5] } });

    const isLine = ['==', ['get', 'z'], 'line'], wide = (a, b, c) => ['interpolate', ['linear'], ['zoom'], 7, a, 12, b, 16, c];
    map.addLayer({
      id: 'section-casing', type: 'line', source: 'sections', filter: isLine, minzoom: 7,
      layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': dark ? '#f3f3f1' : '#ffffff', 'line-width': wide(3, 8, 14), 'line-offset': wide(1, 4, 7) },
    });
    map.addLayer({
      id: 'section-line', type: 'line', source: 'sections', filter: isLine, minzoom: 7,
      layout: { 'line-cap': 'round', 'line-join': 'round' },
      // deux sens contrôlés : chaque trajet est décalé vers sa droite, comme les voitures
      paint: { 'line-width': wide(1.8, 5, 10), 'line-offset': wide(1, 4, 7), 'line-gradient': ['interpolate', ['linear'], ['line-progress'], 0, '#12924f', 0.5, '#e58a00', 1, '#d6202b'] },
    });
    map.addLayer({
      id: 'section-way', type: 'symbol', source: 'sections', filter: isLine, minzoom: 12,
      layout: { 'symbol-placement': 'line', 'symbol-spacing': 70, 'icon-image': 'radar-sens', 'icon-offset': [0, 17], 'icon-size': ['interpolate', ['linear'], ['zoom'], 12, 0.2, 16, 0.4], 'icon-allow-overlap': true },
    });
    map.addLayer({
      id: 'radar-clusters', type: 'circle', source: 'radars', filter: ['has', 'point_count'],
      paint: {
        'circle-color': css('--radar'), 'circle-opacity': 0.9, 'circle-stroke-color': halo, 'circle-stroke-width': 1.5,
        'circle-radius': ['step', ['get', 'point_count'], 12, 25, 15, 100, 19, 500, 25],
      },
    });
    map.addLayer({
      id: 'radar-count', type: 'symbol', source: 'radars', filter: ['has', 'point_count'],
      layout: { 'text-field': ['get', 'point_count_abbreviated'], 'text-font': ['Noto Sans Bold'], 'text-size': 11.5, 'text-allow-overlap': true },
      paint: { 'text-color': dark ? '#111214' : '#ffffff' },
    });
    map.addLayer({
      id: 'radar-points', type: 'circle', source: 'radars', filter: ['!', ['has', 'point_count']], maxzoom: 11,
      paint: {
        'circle-color': css('--radar'), 'circle-stroke-color': halo,
        'circle-radius': 4, 'circle-stroke-width': 1,
      },
    });
    const logoSize = ['interpolate', ['linear'], ['zoom'], 11, 0.5, 14, 0.8, 17, 1.1];
    map.addLayer({
      id: 'section-ends', type: 'symbol', source: 'sections', filter: ['!=', ['get', 'z'], 'line'], minzoom: 10,
      layout: {
        'icon-image': ['concat', 'radar-', ['get', 'z']], 'icon-offset': ['match', ['get', 'z'], 'debut', ['literal', [-20, 0]], ['literal', [0, 0]]], 'icon-size': ['interpolate', ['linear'], ['zoom'], 10, 0.45, 14, 0.7, 17, 0.9], 'icon-allow-overlap': true,
        'text-field': ['step', ['zoom'], '', 12, ['match', ['get', 'z'], 'debut', 'Début', 'Fin']], 'text-font': ['Noto Sans Bold'], 'text-size': 12.5,
        'text-anchor': 'top', 'text-offset': ['match', ['get', 'z'], 'debut', ['literal', [-1.4, 1.1]], ['literal', [0, 1.1]]], 'text-optional': true,
      },
      paint: { 'text-color': dark ? '#ffffff' : '#111214', 'text-halo-color': halo, 'text-halo-width': 1.8 },
    });
    map.addLayer({
      id: 'radar-logos', type: 'symbol', source: 'radars', filter: ['!', ['has', 'point_count']], minzoom: 11,
      layout: { 'icon-image': ['concat', 'radar-', ['get', 't']], 'icon-size': logoSize, 'icon-offset': ['case', ['get', 's'], ['literal', [30, 0]], ['literal', [0, 0]]], 'icon-allow-overlap': true, 'icon-ignore-placement': true },
    });
    map.addLayer({
      id: 'radar-limits', type: 'symbol', source: 'radars', filter: ['all', ['!', ['has', 'point_count']], ['>', ['get', 'v'], 0]], minzoom: 12.5,
      layout: { 'icon-image': ['concat', 'radar-v', ['get', 'v']], 'icon-size': logoSize, 'icon-offset': ['case', ['get', 's'], ['literal', [58, 0]], ['literal', [28, 0]]], 'icon-allow-overlap': true, 'icon-ignore-placement': true },
    });
    addLogos();
    map.addLayer({
      id: 'cluster-halo', type: 'circle', source: 'cams', filter: ['has', 'point_count'],
      paint: {
        'circle-color': dark ? '#f3f3f1' : '#111214',
        'circle-opacity': 0.12,
        'circle-radius': ['step', ['get', 'point_count'], 21, 25, 26, 100, 32, 500, 40],
      },
    });
    map.addLayer({
      id: 'clusters', type: 'circle', source: 'cams', filter: ['has', 'point_count'],
      paint: {
        'circle-color': dark ? '#f3f3f1' : '#111214',
        'circle-radius': ['step', ['get', 'point_count'], 15, 25, 19, 100, 24, 500, 31],
      },
    });
    map.addLayer({
      id: 'cluster-count', type: 'symbol', source: 'cams', filter: ['has', 'point_count'],
      layout: {
        'text-field': ['get', 'point_count_abbreviated'],
        'text-font': ['Noto Sans Bold'],
        'text-size': ['step', ['get', 'point_count'], 12, 100, 13, 500, 14],
        'text-allow-overlap': true,
      },
      paint: { 'text-color': dark ? '#111214' : '#ffffff' },
    });
    map.addLayer({
      id: 'points', type: 'circle', source: 'cams', filter: ['!', ['has', 'point_count']],
      layout: { 'circle-sort-key': ['match', ['get', 'c'], 'vv', 6, 'pvpp', 5, 'tmp', 7, 'hp', 4, 1] },
      paint: {
        'circle-color': colour,
        'circle-radius': ['interpolate', ['linear'], ["zoom"], 12, 3.2, 15, 5.5, 18, 9],
        'circle-stroke-color': halo,
        'circle-stroke-width': ['interpolate', ['linear'], ["zoom"], 12, 0.8, 16, 2],
      },
    });
    map.addLayer({
      id: 'sel-ring', type: 'circle', source: 'sel',
      paint: {
        'circle-color': colour, 'circle-opacity': 0.22,
        'circle-radius': 22, 'circle-stroke-color': colour, 'circle-stroke-width': ['match', ['get', 'c'], 'radar', 2.5, 0],
      },
    });
    map.addLayer({
      id: 'sel-dot', type: 'circle', source: 'sel', filter: ['!=', ['get', 'c'], 'radar'],   // un radar garde son logo visible
      paint: { 'circle-color': colour, 'circle-radius': 9, 'circle-stroke-color': halo, 'circle-stroke-width': 3 },
    });
  }

  function selFeature() {
    const x = radars[selRadar], c = cams[selected] || (x && { lo: x.lo, la: x.la, c: 'radar' });
    return {
      type: 'FeatureCollection',
      features: c ? [{ type: 'Feature', geometry: { type: 'Point', coordinates: [c.lo, c.la] }, properties: { c: c.c } }] : [],
    };
  }

  // Bâtiments du fond de carte trop discrets : on doit voir quel mur arrête la vue.
  function showWalls() {
    const dark = theme === 'dark';
    map.getStyle().layers.filter(l => l['source-layer'] === 'building' && l.type === 'fill').forEach(l => {
      const by = (far, near) => ['interpolate', ['linear'], ['zoom'], 14, far, 16, near];
      map.setPaintProperty(l.id, 'fill-color', dark ? by('#121315', '#2a2c31') : by('#e9e9e6', '#d3d3ce'));
      map.setPaintProperty(l.id, 'fill-outline-color', dark ? by('#1b1c1f', '#5c606a') : by('#dededa', '#a3a39c'));
    });
  }

  // noms des lieux en français plutôt qu'en anglais
  function frenchNames() {
    map.getStyle().layers.forEach(l => {
      if (l.source !== 'openmaptiles' || !/name/.test(JSON.stringify(l.layout?.['text-field'] || ''))) return;
      map.setLayoutProperty(l.id, 'text-field', ['coalesce', ['get', 'name:fr'], ['get', 'name'], ['get', 'name_en']]);
    });
  }
  map.on('style.load', () => { frenchNames(); showWalls(); addLayers(); updateFov(); });
  map.on('load', updateCounter);
  map.on('moveend', updateCounter);
  map.on('load', () => updateFov());

  map.on('click', e => {
    $('q').blur();
    hideResults();
    const pad = 12;
    const box = [[e.point.x - pad, e.point.y - pad], [e.point.x + pad, e.point.y + pad]];
    if (!map.getLayer('points')) return;
    const hits = map.queryRenderedFeatures(box, { layers: ['points', 'clusters', 'radar-points', 'radar-clusters', 'radar-logos', 'radar-limits', 'section-ends', 'section-line'] });
    if (!hits.length) { closeSheets(); return; }

    // le plus proche du doigt
    let best = hits[0], bestD = Infinity;
    for (const f of hits) {
      if (f.geometry.type !== 'Point') { if (bestD === Infinity) best = f; continue; }
      const p = map.project(f.geometry.coordinates);
      const d = (p.x - e.point.x) ** 2 + (p.y - e.point.y) ** 2;
      if (d < bestD) { bestD = d; best = f; }
    }
    if (best.properties.cluster) {
      map.getSource(best.source).getClusterExpansionZoom(best.properties.cluster_id).then(z => {
        map.easeTo({ center: best.geometry.coordinates, zoom: Math.min(z + 0.4, 18), duration: 450 });
      });
    } else if (best.source === 'radars' || best.source === 'sections') {
      selectRadar(best.properties.i);
    } else {
      select(best.properties.i);
    }
  });

  // ---------- Compteur ----------
  function updateCounter() {
    const b = map.getBounds();
    const w = b.getWest(), e = b.getEast(), s = b.getSouth(), n = b.getNorth();
    let inView = 0, total = 0;
    for (const c of cams) {
      if (!shown(c)) continue;
      total++;
      if (c.lo >= w && c.lo <= e && c.la >= s && c.la <= n) inView++;
    }
    let nr = 0;
    if (radarsOn) for (const x of radars) if (x.lo >= w && x.lo <= e && x.la >= s && x.la <= n) nr++;
    const plus = nr ? ` · <b>${fmt(nr)}</b> radar${nr > 1 ? 's' : ''}` : '';
    $('counter').innerHTML = inView === total
      ? `<b>${fmt(total)}</b> sites${plus}`
      : `<b>${fmt(inView)}</b> sur ${fmt(total)} sites${plus}`;
  }

  // ---------- Filtres ----------
  const chips = $('chips');
  CATS.forEach(cat => {
    const b = document.createElement('button');
    b.className = 'chip';
    b.type = 'button';
    b.style.setProperty('--c', `var(--${cat.id})`);
    b.setAttribute('aria-pressed', 'true');
    b.dataset.cat = cat.id;
    b.innerHTML = `<i></i><span>${cat.label}</span><small></small>`;
    b.addEventListener('click', () => {
      const on = !active.has(cat.id);
      on ? active.add(cat.id) : active.delete(cat.id);
      b.setAttribute('aria-pressed', String(on));
      const src = map.getSource('cams');
      if (src) src.setData(geojson());
      updateFov();
      updateHud();
      if (selected >= 0 && !shown(cams[selected])) closeSheets();
      updateCounter();
    });
    chips.appendChild(b);
  });

  // les compteurs des pastilles ne comptent que les caméras réellement affichables
  const chipCounts = () => chips.querySelectorAll('.chip[data-cat]').forEach(b => {
    b.querySelector('small').textContent =
      fmt(cams.filter(c => c.c === b.dataset.cat).length);
  });
  chipCounts();

  // radars : un seul bouton, le type est dans la fiche
  const chipRadar = document.createElement('button');
  chipRadar.className = 'chip';
  chipRadar.type = 'button';
  chipRadar.hidden = true;
  chipRadar.style.setProperty('--c', 'var(--radar)');
  chipRadar.setAttribute('aria-pressed', String(radarsOn));
  chipRadar.innerHTML = '<i></i><span>Radars</span><small></small>';
  chipRadar.addEventListener('click', () => {
    radarsOn = !radarsOn;
    store.set('radars', radarsOn ? '1' : '0');
    chipRadar.setAttribute('aria-pressed', String(radarsOn));
    map.getSource('radars')?.setData(radarGeo());
    map.getSource('sections')?.setData(sectionGeo());
    if (!radarsOn && selRadar >= 0) closeSheets();
    updateCounter();
  });
  chips.insertBefore(chipRadar, chips.children[2] || null);   // visible sans défiler sur un téléphone
  const json = u => fetch(u, { cache: 'no-cache' }).then(r => r.ok ? r.json() : Promise.reject(new Error(r.status)));
  Promise.all([json('data/radars.json'), json('data/troncons.json').catch(() => ({}))])
    .then(([j, t]) => {
      radars = j.r;
      sections = t;
      new Set(radars.map(x => x.v).filter(Boolean)).forEach(v => loadLogo('radar-v' + v, RadarIcons.limit(v)));
      radarDate = j.date.split('-').reverse().join('/');
      chipRadar.hidden = false;
      chipRadar.querySelector('small').textContent = fmt(radars.length);
      const el3 = $('radar-date');
      if (el3) el3.textContent = `${fmt(radars.length)} radars, liste du ${radarDate}.`;
      map.getSource('radars')?.setData(radarGeo());
      map.getSource('sections')?.setData(sectionGeo());
      updateCounter();
    })
    .catch(() => toast('Les radars n\'ont pas pu être chargés.'));


  // ---------- Fiche caméra ----------
  const sheet = $('sheet'), info = $('info'), scrim = $('scrim');
  let reverseToken = 0;

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  // fiche en bas de l'écran (téléphone tenu droit), sinon à gauche
  const bottomSheet = () => innerWidth < (innerHeight <= 500 ? 560 : 720);

  function selectRadar(i) {
    setFollow(false);
    selected = -1;
    selRadar = i;
    const x = radars[i];
    map.getSource('sel')?.setData(selFeature());
    updateFov();
    const body = $('sheet-body');
    body.textContent = '';
    const badge = el('span', 'badge');
    badge.style.setProperty('--c', 'var(--radar)');
    badge.append(el('i'), document.createTextNode('Radar'));
    body.append(badge, el('h2', '', RADAR[x.t]), el('p', 'sub', [x.n && `Près de : ${x.n}`, x.c].filter(Boolean).join(', ')));
    const facts = el('dl', 'facts');
    const fact = (k, v, wide) => {
      if (!v) return;
      const d = el('div', wide ? 'wide' : '');
      d.append(el('dt', '', k), el('dd', '', v));
      facts.append(d);
    };
    const none = { ETFR: 'Contrôle le feu, pas la vitesse', ETPN: 'Contrôle le passage à niveau, pas la vitesse' };
    fact(x.t === 'ETD' ? 'Limite (voitures)' : 'Limite', x.v ? `${x.v} km/h` : none[x.t] || 'Non indiquée', !x.v || x.t === 'ETVM');
    const sec = x.t === 'ETVM' && sections[x.i];
    if (x.t === 'ETVM') fact('Longueur contrôlée', sec ? `≈ ${fmtDist(sec.m)}, du rond vert (début) au damier (fin)` : 'Début et fin non connus', true);
    fact('Mise en service', x.d);
    fact('N° du radar', x.i);
    fact('Coordonnées', `${x.la.toFixed(5)}, ${x.lo.toFixed(5)}`, true);
    body.append(facts);
    const actions = el('div', 'actions');
    const sv = el('a', 'btn primary', 'Voir la rue');
    sv.href = `https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${x.la},${x.lo}`;
    const go = el('a', 'btn', 'Itinéraire');
    go.href = `https://www.google.com/maps/dir/?api=1&destination=${x.la},${x.lo}`;
    for (const a of [sv, go]) { a.target = '_blank'; a.rel = 'noopener'; }
    actions.append(sv, go);
    body.append(actions, el('p', 'src', `Source : ministère de l'Intérieur, liste des radars fixes en France (data.gouv.fr, ${radarDate}). Rue et commune : adresse la plus proche, IGN.${sec ? ' Début et fin du tronçon : © contributeurs OpenStreetMap ; trajet : IGN.' : ''}`));
    openSheet(sheet, false);
    sheet.scrollTop = 0;
    const pad = { top: 0, right: 0, bottom: 0, left: 0, ...(bottomSheet() ? { bottom: Math.min(sheet.offsetHeight, innerHeight * 0.6), top: 120 } : { left: 440 }) };
    const all = sec && sec.p.reduce((b, p) => b.extend([p[1], p[0]]), new maplibregl.LngLatBounds([x.lo, x.la], [x.lo, x.la]));
    const cam = all && map.cameraForBounds(all, { padding: { top: pad.top + 60, right: 150, bottom: pad.bottom + 90, left: pad.left + 60 }, maxZoom: 15 });
    if (cam) map.easeTo({ ...cam, padding: { top: 0, right: 0, bottom: 0, left: 0 }, duration: 600 });
    else map.easeTo({ center: [x.lo, x.la], zoom: Math.max(map.getZoom(), 14.5), padding: pad, duration: 500 });
  }

  function select(i) {
    setFollow(false);
    selRadar = -1;
    selected = i;
    const c = cams[i];
    const cat = CAT[c.c];
    map.getSource('sel')?.setData(selFeature());
    updateFov();

    const body = $('sheet-body');
    body.textContent = '';

    const badge = el('span', 'badge');
    badge.style.setProperty('--c', `var(--${c.c})`);
    badge.append(el('i'), document.createTextNode(cat.long));
    body.append(badge);

    const title = el('h2', '', c.n);
    const sub = el('p', 'sub', c.cp ? `${c.cp} ${TOWNS[c.cp] || 'Paris'}` : '');
    body.append(title, sub);

    const facts = el('dl', 'facts');
    const fact = (k, v, wide) => {
      if (!v) return;
      const d = el('div', wide ? 'wide' : '');
      d.append(el('dt', '', k), el('dd', '', v));
      facts.append(d);
      return d.lastChild;
    };
    fact('Opérateur', c.o || 'Préfecture de police de Paris', true);
    fact('Sur place', c.nb > 1 ? `${c.nb} caméras à cet emplacement` : '', true);
    fact('Mise en service', c.d);
    if (c.e) fact(c.c === 'ret' ? 'Autorisée jusqu\'au' : 'Fin de l\'autorisation', c.e.split('-').reverse().join('/'));
    fact(c.e ? 'N° arrêté' : 'N° du site', c.id);
    fact('Usage', c.c === 'vv' ? 'Caméra du PVPP accessible aux agents de la Ville de Paris, qui s\'en servent pour la vidéo-verbalisation'
      : c.pv ? 'Autorisée pour la vidéo-verbalisation'
      : c.c === 'pvpp' ? 'Consultée par la police ; pas ouverte aux agents de la Ville de Paris dans l\'arrêté de 2023' : '', true);
    fact('Position', c.ap ? 'Approximative' : '');
    fact('Champ de vision estimé', c.nz ? 'Non calculé ici' : `${c.s === 'tp' ? 'Orientation inconnue, calculé à 360°' : 'Dôme orientable à 360°'} · identification ≈ ${R1} m · détection ≈ ${R2} m`, true);
    fact('Surface visible', fovArea(i) || (FOV || c.nz ? '' : 'Chargement…'), true);
    if (!FOV && !c.nz) facts.lastElementChild.lastElementChild.id = 'area-dd';
    if (me) fact('Distance', `À ${fmtDist(metres(me, c))} de vous`, true).id = 'dist-dd';
    fact('Coordonnées', `${c.la.toFixed(5)}, ${c.lo.toFixed(5)}`, facts.querySelectorAll('div:not(.wide)').length % 2 === 0);
    body.append(facts);

    // plusieurs sites officiels au même point : un seul est cliquable sur la carte
    const others = cams.map((x, j) => j).filter(j => j !== i && cams[j].la === c.la && cams[j].lo === c.lo && shown(cams[j]));
    if (others.length) {
      const box = el('div', 'others');
      box.append(el('p', 'others-k', others.length > 1 ? `${others.length} autres sites au même endroit` : 'Autre site au même endroit'));
      for (const j of others) {
        const b = el('button', 'other');
        b.type = 'button';
        b.style.setProperty('--c', `var(--${cams[j].c})`);
        b.append(el('i'), el('span', '', cams[j].n), el('span', 'other-id', `n° ${cams[j].id}`));
        b.addEventListener('click', () => select(j));
        box.append(b);
      }
      body.append(box);
    }

    const actions = el('div', 'actions');
    const sv = el('a', 'btn primary', 'Voir la rue');
    sv.href = `https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${c.la},${c.lo}`;
    const go = el('a', 'btn', 'Itinéraire');
    go.href = `https://www.google.com/maps/dir/?api=1&destination=${c.la},${c.lo}&travelmode=walking`;
    for (const a of [sv, go]) { a.target = '_blank'; a.rel = 'noopener'; }
    actions.append(sv, go);
    body.append(actions);

    const src = el('p', 'src', c.s === 'pp'
      ? 'Source : Préfecture de police, carte officielle du plan de vidéoprotection (export du 15 novembre 2018, data.gouv.fr).' + (c.c === 'ret' ? ' Absente de la liste de juillet 2023, ou marquée abandonnée ou retirée.' : '')
      : c.s === 'tp'
        ? `Source : arrêté du préfet de police n° ${c.id}, Bulletin officiel de la Ville de Paris.`
      : c.s === 'ar'
        ? 'Source : arrêté du préfet de police n° 2023-0727 du 18 juillet 2023, Bulletin officiel de la Ville de Paris. Emplacement placé d\'après l\'adresse.'
        : 'Source : arrêté du préfet de police, Bulletin officiel de la Ville de Paris du 1er février 2019. Emplacement placé d\'après l\'adresse.' + (c.c === 'ret' ? ' Absente de la liste de juillet 2023, ou marquée abandonnée ou retirée.' : ''));
    body.append(src);

    openSheet(sheet, false);
    sheet.scrollTop = 0;

    // centre la caméra dans la partie visible au-dessus de la fiche
    const narrow = bottomSheet();
    map.easeTo({
      center: [c.lo, c.la],
      zoom: Math.max(map.getZoom(), 15.5),
      padding: narrow ? { bottom: Math.min(sheet.offsetHeight, innerHeight * 0.6), top: 120 } : { left: 440 },
      duration: 500,
    });

    // adresse la plus proche (Base Adresse Nationale)
    const token = ++reverseToken;
    fetch(`${GEOCODER}/reverse?lon=${c.lo}&lat=${c.la}&limit=1`)
      .then(r => r.ok ? r.json() : null)
      .then(j => {
        const p = j?.features?.[0]?.properties;
        if (!p || token !== reverseToken) return;
        const addr = [p.name, [p.postcode, p.city].filter(Boolean).join(' ')].filter(Boolean).join(', ');
        sub.textContent = `Près de ${addr}`;
      })
      .catch(() => {});
  }

  let focusBefore = null;   // élément à reprendre au clavier une fois la fiche fermée
  function openSheet(s, modal) {
    if (!document.querySelector('.sheet.open')) focusBefore = document.activeElement;
    for (const o of [sheet, info]) if (o !== s) hide(o);
    s.style.transform = '';
    s.classList.add('open');
    s.setAttribute('aria-hidden', 'false');
    scrim.hidden = !modal;
    s.focus({ preventScroll: true });
  }
  function hide(s) {
    s.classList.remove('open');
    s.style.transform = '';
    s.setAttribute('aria-hidden', 'true');
  }
  function closeSheets() {
    // pas vers la recherche : sur un téléphone, le clavier se rouvrirait
    if (document.activeElement?.closest('.sheet') && focusBefore && focusBefore !== $('q')) focusBefore.focus({ preventScroll: true });
    focusBefore = null;
    hide(sheet); hide(info);
    scrim.hidden = true;
    if (selected >= 0 || selRadar >= 0) {
      selected = selRadar = -1;
      updateFov();
      map.getSource('sel')?.setData(selFeature());
      map.easeTo({ padding: { top: 0, bottom: 0, left: 0, right: 0 }, duration: 250 });
    }
  }
  scrim.addEventListener('click', closeSheets);
  document.querySelectorAll('[data-close]').forEach(b => b.addEventListener('click', closeSheets));
  document.addEventListener('keydown', e => { if (e.key === 'Escape') { closeSheets(); hideResults(); } });

  // glisser vers le bas pour fermer
  for (const s of [sheet, info]) {
    let y0 = null, dy = 0;
    s.addEventListener('touchstart', e => {
      y0 = s.scrollTop <= 0 ? e.touches[0].clientY : null;
      dy = 0;
    }, { passive: true });
    s.addEventListener('touchmove', e => {
      if (y0 == null) return;
      dy = e.touches[0].clientY - y0;
      if (dy > 0) { s.classList.add('dragging'); s.style.transform = `translateY(${dy}px)`; }
    }, { passive: true });
    s.addEventListener('touchend', () => {
      s.classList.remove('dragging');
      if (dy > 90) closeSheets(); else s.style.transform = '';
      y0 = null;
    });
  }

  // ---------- À propos ----------
  $('info-total').innerHTML = `<b>${fmt((totals.vv || 0) + (totals.pvpp || 0))}</b> sites du plan de vidéoprotection de la Préfecture de police, dont <b>${fmt(totals.vv || 0)}</b> ouverts aux agents de la Ville de Paris pour la vidéo-verbalisation. Un site porte souvent plusieurs caméras : fin 2022, la Préfecture en comptait 4 055 sur 1 475 sites.`;
  $('btn-info').addEventListener('click', () => { hideResults(); openSheet(info, true); info.scrollTop = 0; });

  // ---------- Thème ----------
  $('btn-theme').addEventListener('click', () => {
    theme = theme === 'dark' ? 'light' : 'dark';
    root.dataset.theme = theme;
    store.set('theme', theme);
    map.setStyle(STYLES[theme], { diff: false });
  });

  // ---------- Champ de vision ----------
  // Les polygones de visibilité sont calculés hors ligne (tools/build_fov.py) à partir des
  // façades de tous les bâtiments de Paris, puis chargés tels quels (data/fov.js).
  const KY = 110574, RAD = Math.PI / 180;
  const kx = lat => 111320 * Math.cos(lat * RAD);
  const FOV_ZOOM = 11;
  let FOV = null, R1 = 50, R2 = 150;
  // 2,2 Mo : chargés une fois la carte affichée
  const version = new URL(document.currentScript.src).search;
  let fovAsked = false;
  function loadFov(again) {
    if (fovAsked && again !== 'again') return;
    fovAsked = true;
    const tag = document.createElement('script');
    tag.src = 'data/fov.js' + version;
    tag.onload = () => {
      const f = window.FOV;
      if (!f || f.v !== 2 || f.n !== nBase) return;
      FOV = f; R1 = f.r1; R2 = f.r2;
      fovKey = '';
      updateFov();
      const dd = $('area-dd');
      if (dd && selected >= 0) dd.textContent = fovArea(selected);
    };
    tag.onerror = () => {
      tag.remove();
      if (again !== 'again') setTimeout(loadFov, 3000, 'again');   // coupure passagère : un second essai avant de prévenir
      else toast('Les champs de vision n\'ont pas pu être chargés.');
    };
    document.head.append(tag);
  }
  map.once('load', loadFov);
  setTimeout(loadFov, 4000);   // fond de carte lent ou en panne
  const fovCache = new Map();
  function fovOf(i) {
    let v = fovCache.get(i);
    if (v || !FOV || cams[i].nz) return v || null;
    const c = cams[i], g = FovGeom.decode(c.f || FOV.d[i]), KX = kx(c.la);
    const ll = zone => zone.map(poly => poly.map(ring => {
      const out = ring.map(p => [c.lo + p[0] / KX, c.la + p[1] / KY]);
      out.push(out[0]);
      return out;
    }));
    v = { det: ll(g.det), id: ll(g.id), area: g.area };
    fovCache.set(i, v);
    return v;
  }

  function fovArea(i) {
    const v = fovOf(i);
    if (!v) return '';
    const pct = Math.round(v.area / (Math.PI * R2 * R2) * 100);
    return `≈ ${fmt(Math.round(v.area / 10) * 10)} m², soit ${pct} % du disque de ${R2} m ; le reste est masqué par les bâtiments et les murs`;
  }

  const feats = (i, v) => ['det', 'id'].map(z => ({
    type: 'Feature', geometry: { type: 'MultiPolygon', coordinates: v[z] }, properties: { c: cams[i].c, z, i },
  }));

  let fovKey = '';
  let fovOn = store.get('fov') !== '0';

  function updateFov() {
    const src = map.getSource('fov'), selSrc = map.getSource('sel-fov');
    if (!src || !selSrc) return;
    const key = (fovOn ? '1' : '0') + [...active].join(',');
    if (key !== fovKey) {
      fovKey = key;
      const out = [];
      // une caméra retirée ne couvre plus rien : sa zone n'apparaît que si on la sélectionne
      if (fovOn) cams.forEach((c, i) => { const v = shown(c) && c.c !== 'ret' && fovOf(i); if (v) out.push(...feats(i, v)); });
      src.setData({ type: 'FeatureCollection', features: out });
    }
    const sv = selected >= 0 ? fovOf(selected) : null;
    selSrc.setData({ type: 'FeatureCollection', features: sv ? feats(selected, sv) : [] });
    updateSeen();
  }

  // Caméras dont le champ estimé contient ma position
  let seen = null;
  function updateSeen() {
    seen = null;
    if (me && FOV) {
      let best = Infinity;
      seen = { n: 0, close: 0, first: -1 };
      for (let i = 0; i < cams.length; i++) {
        const c = cams[i];
        if (!shown(c) || c.c === 'ret') continue;
        const d = metres(me, c);
        if (d > R2 + 45) continue;
        const v = fovOf(i);
        if (!v || !FovGeom.inZone(v.det, me.lo, me.la)) continue;
        seen.n++;
        if (FovGeom.inZone(v.id, me.lo, me.la)) seen.close++;
        if (d < best) { best = d; seen.first = i; }
      }
    }
    const el2 = $('hud-seen-v');
    if (el2) {
      el2.textContent = seen ? String(seen.n) : '—';
      $('hud-seen').classList.toggle('alert', !!seen && seen.n > 0);
    }
  }

  const btnFov = $('btn-fov');
  btnFov.setAttribute('aria-pressed', String(fovOn));
  btnFov.addEventListener('click', () => {
    fovOn = !fovOn;
    store.set('fov', fovOn ? '1' : '0');
    btnFov.setAttribute('aria-pressed', String(fovOn));
    updateFov();
    if (fovOn && map.getZoom() < FOV_ZOOM) toast('Zoomez pour voir les zones couvertes.');
  });

  // ---------- Position, suivi, distances ----------
  const metres = (a, b) => Math.hypot((a.lo - b.lo) * kx(a.la), (a.la - b.la) * KY);
  const fmtDist = m => m < 1000 ? `${Math.round(m)} m` : `${(m / 1000).toLocaleString('fr-FR', { minimumFractionDigits: m < 10000 ? 2 : 1, maximumFractionDigits: m < 10000 ? 2 : 1 })} km`;

  // ?demo : marche simulée, pour tester sans GPS
  function demoGeo() {
    if (!new URLSearchParams(location.search).has('demo')) return null;
    // le long de la rue de Rivoli, de la rue du Pont Louis-Philippe à la rue de Castiglione
    const path = [[2.356689, 48.856203], [2.353876, 48.856859], [2.349639, 48.857956], [2.348149, 48.858633],
      [2.344735, 48.859651], [2.338977, 48.861557], [2.333677, 48.863156], [2.330023, 48.86433], [2.327327, 48.865206]];
    return {
      watchPosition(ok) {
        let seg = 0, t = 0;
        const tick = () => {
          const a = path[seg], b = path[seg + 1];
          const len = metres({ lo: a[0], la: a[1] }, { lo: b[0], la: b[1] });
          ok({ coords: {
            longitude: a[0] + (b[0] - a[0]) * t, latitude: a[1] + (b[1] - a[1]) * t, accuracy: 14, speed: 8,
            heading: (Math.atan2((b[0] - a[0]) * kx(a[1]), (b[1] - a[1]) * KY) * 180 / Math.PI + 360) % 360,
          } });
          t += 8 / len;
          if (t >= 1) { t = 0; seg = (seg + 1) % (path.length - 1); }
        };
        tick();
        return setInterval(tick, 1000);
      },
      clearWatch(id) { clearInterval(id); },
    };
  }

  const geo = demoGeo() || navigator.geolocation;
  const btnLocate = $('btn-locate');
  let me = null, meMarker = null, watchId = null, following = false, firstFix = true;
  let goalZoom = null;   // zoom visé au départ du suivi : un relevé GPS qui arrive pendant l'animation ne doit pas l'annuler
  let trip = 0, tripFrom = null, nearest = -1, compass = null;

  function accFeature() {
    if (!me || !(me.acc > 8)) return { type: 'FeatureCollection', features: [] };
    const ring = [], KX = kx(me.la);
    for (let k = 0; k <= 48; k++) {
      const a = k / 48 * 2 * Math.PI;
      ring.push([me.lo + Math.sin(a) * me.acc / KX, me.la + Math.cos(a) * me.acc / KY]);
    }
    return { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Polygon', coordinates: [ring] }, properties: {} }] };
  }

  function setFollow(v) {
    following = v;
    btnLocate.classList.toggle('on', v);
    btnLocate.setAttribute('aria-pressed', String(v));
    btnLocate.setAttribute('aria-label', v ? 'Ne plus suivre ma position' : 'Suivre ma position');
  }

  function drawHeading() {
    if (!meMarker) return;
    const h = me && me.heading != null ? me.heading : compass;
    const node = meMarker.getElement();
    node.classList.toggle('has-heading', h != null);
    if (h != null) node.style.setProperty('--h', `${h}deg`);
  }

  function updateHud() {
    if (!me) return;
    let best = Infinity;
    nearest = -1;
    for (let i = 0; i < cams.length; i++) {
      const c = cams[i];
      if (!shown(c)) continue;
      const d = metres(me, c);
      if (d < best) { best = d; nearest = i; }
    }
    $('hud').hidden = false;
    $('hud-near-v').textContent = nearest >= 0 ? fmtDist(best) : '—';
    $('hud-dot').style.setProperty('--c', nearest >= 0 ? `var(--${cams[nearest].c})` : 'var(--muted)');
    $('hud-trip-v').textContent = fmtDist(trip);
    const dd = $('dist-dd');
    if (dd && selected >= 0) dd.textContent = `À ${fmtDist(metres(me, cams[selected]))} de vous`;
    updateSeen();
  }

  function onPosition(pos) {
    const k = pos.coords;
    const moving = k.speed != null && k.speed > 0.6 && k.heading != null && !Number.isNaN(k.heading);
    me = { lo: k.longitude, la: k.latitude, acc: k.accuracy, heading: moving ? k.heading : null };
    btnLocate.classList.remove('busy');

    if (!meMarker) {
      const node = el('div', 'me');
      node.append(el('span', 'me-cone'), el('span', 'me-dot'));
      meMarker = new maplibregl.Marker({ element: node }).setLngLat([me.lo, me.la]).addTo(map);
    } else meMarker.setLngLat([me.lo, me.la]);
    drawHeading();
    map.getSource('me-acc')?.setData(accFeature());

    // kilométrage : on ignore les sauts du GPS et le bruit à l'arrêt
    if (!tripFrom) tripFrom = me;
    else {
      const d = metres(tripFrom, me);
      if (k.accuracy <= 40 && d >= Math.max(4, k.accuracy * 0.3) && d < 400) { trip += d; tripFrom = me; }
      else if (d >= 400) tripFrom = me;
    }

    if (firstFix) {
      firstFix = false;
      const inside = me.lo > BOUNDS[0][0] && me.lo < BOUNDS[1][0] && me.la > BOUNDS[0][1] && me.la < BOUNDS[1][1];
      setFollow(true);
      goalZoom = Math.max(map.getZoom(), inside ? 16 : 13);
      map.easeTo({ center: [me.lo, me.la], zoom: goalZoom, duration: 900 });
      if (!inside) toast('Hors de Paris, seuls les radars sont recensés, pas les caméras.');
    } else if (following) {
      if (goalZoom != null && map.getZoom() > goalZoom - 0.05) goalZoom = null;
      // zoom d'arrivée en cours : on le laisse finir, le relevé suivant recentrera
      if (goalZoom == null || !map.isMoving()) {
        map.easeTo({ center: [me.lo, me.la], ...(goalZoom != null ? { zoom: goalZoom } : {}), padding: { top: 0, right: 0, bottom: 0, left: 0 }, duration: 700, easing: t => t });
      }
    }
    updateHud();
  }

  function onPositionError(err) {
    btnLocate.classList.remove('busy');
    if (err.code === 1) {
      if (watchId != null) geo.clearWatch(watchId);
      watchId = null;
      setFollow(false);
      toast('Localisation refusée. Autorisez-la dans les réglages du navigateur pour ce site.');
    } else if (!me) toast('Position introuvable pour le moment.');
  }

  function startWatch() {
    if (!geo) return toast('La géolocalisation n\'est pas disponible sur cet appareil.');
    if (watchId != null) return;
    btnLocate.classList.add('busy');
    firstFix = true;
    watchId = geo.watchPosition(onPosition, onPositionError, { enableHighAccuracy: true, maximumAge: 2000, timeout: 20000 });
  }

  function startCompass() {
    if (compass !== null || typeof DeviceOrientationEvent === 'undefined') return;
    const listen = () => {
      compass = undefined;
      const on = e => {
        const h = e.webkitCompassHeading != null ? e.webkitCompassHeading : (e.absolute && e.alpha != null ? 360 - e.alpha : null);
        if (h == null) return;
        compass = h;
        drawHeading();
      };
      addEventListener('deviceorientationabsolute', on);
      addEventListener('deviceorientation', on);
    };
    if (typeof DeviceOrientationEvent.requestPermission === 'function') {
      DeviceOrientationEvent.requestPermission().then(r => { if (r === 'granted') listen(); }).catch(() => {});
    } else listen();
  }

  btnLocate.addEventListener('click', () => {
    startCompass();
    if (watchId == null) return startWatch();
    if (!me) return;
    setFollow(!following);
    if (following) {
      closeSheets();
      goalZoom = Math.max(map.getZoom(), 16);
      map.easeTo({ center: [me.lo, me.la], zoom: goalZoom, duration: 600 });
    }
  });
  map.on('zoomstart', e => { if (e.originalEvent) goalZoom = null; });   // la personne zoome elle-même
  map.on('dragstart', e => { if (e.originalEvent && following) setFollow(false); });

  $('hud-near').addEventListener('click', () => { if (nearest >= 0) select(nearest); });
  $('hud-seen').addEventListener('click', () => {
    if (seen && seen.first >= 0) select(seen.first);
    else toast(seen ? 'Aucune caméra recensée ne couvre votre position.'
      : me ? 'Les champs de vision ne sont pas encore chargés.' : 'Activez la localisation pour savoir quelles caméras vous voient.');
  });
  $('hud-trip').addEventListener('click', () => {
    if (trip < 1) return;
    trip = 0; tripFrom = me;
    updateHud();
    toast('Compteur de distance remis à zéro.');
  });

  // position déjà autorisée lors d'une visite précédente : on la reprend ; sinon on attend le clic sur le bouton
  if (geo === navigator.geolocation) {
    navigator.permissions?.query({ name: 'geolocation' }).then(p => { if (p.state === 'granted') startWatch(); }).catch(() => {});
  }

  let toastTimer;
  function toast(msg) {
    const t = $('toast');
    t.textContent = msg;
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, 3600);
  }

  // ---------- Recherche ----------
  const q = $('q'), results = $('results'), clear = $('clear');
  const fold = s => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
  const named = cams.map((c, i) => c.n ? { i, f: fold(c.n) } : null).filter(Boolean);
  let searchTimer, searchToken = 0;

  const ICON_PIN = '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 21s7-6.2 7-11.5A7 7 0 0 0 5 9.5C5 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.4"/></svg>';
  const ICON_CAM = '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2.2" class="fill"/></svg>';

  // clavier ouvert : iOS ne réduit que la zone visible, la liste doit s'arrêter au-dessus
  const fitKeyboard = () => root.style.setProperty('--vvh', `${Math.round(visualViewport.height)}px`);
  if (window.visualViewport) { fitKeyboard(); visualViewport.addEventListener('resize', fitKeyboard); }

  // point posé sur l'adresse choisie
  let spot = null;
  function setSpot(lngLat, label) {
    spot?.remove();
    spot = null;
    if (!lngLat) return;
    const node = el('div', 'spot');
    node.append(el('span', 'spot-dot'), el('span', 'spot-label', label));
    spot = new maplibregl.Marker({ element: node }).setLngLat(lngLat).addTo(map);
  }

  function hideResults() { results.hidden = true; results.textContent = ''; }

  function row(icon, main, sub, onPick, colour) {
    const li = el('li');
    const b = el('button');
    b.type = 'button';
    b.innerHTML = icon;
    if (colour) b.firstElementChild.style.color = `var(--${colour})`;
    const t = el('span');
    t.append(el('span', 'r-main', main), el('span', 'r-sub', sub));
    b.append(t);
    b.addEventListener('click', () => { hideResults(); q.blur(); onPick(); });
    li.append(b);
    return li;
  }

  function search() {
    const text = q.value.trim();
    clear.hidden = !q.value;
    if (text.length < 3) return hideResults();
    const token = ++searchToken;

    const words = fold(text).split(/\s+/).filter(Boolean);
    const camRows = named.filter(n => words.every(w => n.f.includes(w))).slice(0, 4).map(n => {
      const c = cams[n.i];
      return row(ICON_CAM, c.n, `Caméra · ${CAT[c.c].label}`, () => select(n.i), c.c);
    });

    const render = addrRows => {
      if (token !== searchToken) return;
      results.textContent = '';
      const rows = [...addrRows, ...camRows];
      if (!rows.length) {
        const li = el('li');
        const d = el('button');
        d.disabled = true;
        d.append(el('span', 'r-sub', 'Aucun résultat'));
        li.append(d);
        rows.push(li);
      }
      results.append(...rows);
      results.hidden = false;
    };

    fetch(`${GEOCODER}/search?q=${encodeURIComponent(text)}&limit=6&lat=${PARIS[1]}&lon=${PARIS[0]}`)
      .then(r => r.ok ? r.json() : { features: [] })
      .then(j => render((j.features || [])
        .slice(0, 4)
        .map(f => {
          const p = f.properties;
          return row(ICON_PIN, p.name || p.label, [p.postcode, p.city].filter(Boolean).join(' '), () => {
            q.value = p.name || p.label;
            closeSheets();
            setFollow(false);   // sinon le GPS ramène aussitôt la carte sur soi
            const town = p.type === 'municipality';
            setSpot(town ? null : f.geometry.coordinates, p.name || p.label);
            map.flyTo({ center: f.geometry.coordinates, zoom: town ? 13.5 : 17, padding: { top: 0, right: 0, bottom: 0, left: 0 }, duration: 900 });
          });
        })))
      .catch(() => render([]));
  }

  q.addEventListener('input', () => { clearTimeout(searchTimer); searchTimer = setTimeout(search, 220); });
  q.addEventListener('focus', () => { if (q.value.trim().length >= 3) search(); });
  q.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); results.querySelector('button:not([disabled])')?.click(); }
  });
  clear.addEventListener('click', () => { q.value = ''; clear.hidden = true; setSpot(null); hideResults(); q.focus(); });
})();
