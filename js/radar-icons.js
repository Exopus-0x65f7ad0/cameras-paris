// Dessins des radars, un par type de la liste officielle. Grille de 24 x 24 ; « S » = trait, « F » = plein.
(function (root) {
  'use strict';
  var G = {
    // fixe : boîtier sur pied, objectif
    ETF: '<rect class="S" x="6" y="4" width="12" height="11" rx="2"/><circle class="F" cx="12" cy="9.5" r="2.6"/><path class="S" d="M12 15v5M8.5 20h7"/>',
    // discriminant : voiture au-dessus d'un camion
    ETD: '<path class="F" d="M6.5 7.6 8 4.4h6l2 3.2h1.6v2.6H5V7.6z"/><path class="F" d="M3.5 13h10v6h-10zM14.5 14.6h3.2l2.8 2.4v2h-6z"/><circle class="F" cx="7" cy="19.8" r="1.6"/><circle class="F" cx="17" cy="19.8" r="1.6"/>',
    // tourelle : long mât, tête haute
    ETT: '<rect class="F" x="8" y="2.8" width="8" height="6.4" rx="1.6"/><path class="S" d="M12 9v11.5M8.5 20.5h7"/><path class="S" d="M18.6 3.6a4 4 0 0 1 0 4.8M5.4 3.6a4 4 0 0 0 0 4.8"/>',
    // feu rouge : feu tricolore, lampe du haut allumée
    ETFR: '<rect class="S" x="7.5" y="2.8" width="9" height="18.4" rx="3"/><circle class="F" cx="12" cy="7" r="2.3"/><circle class="S thin" cx="12" cy="12" r="1.6"/><circle class="S thin" cx="12" cy="17" r="1.6"/>',
    // passage à niveau : croix de Saint-André et rail
    ETPN: '<path class="S fat" d="M5 4.5 19 14M19 4.5 5 14"/><path class="S" d="M4 18h16M4 21h16"/><path class="S thin" d="M7.5 17v5M12 17v5M16.5 17v5"/>',
    // tronçon : deux bornes reliées
    ETVM: '<circle class="S" cx="5.5" cy="17.5" r="2.7"/><circle class="F" cx="18.5" cy="6.5" r="3.2"/><path class="S dash" d="M8 16c5-.5 2.5-7.5 7.4-8.6"/>',
    // urbain : petit boîtier devant des immeubles
    ETU: '<path class="S" d="M3.5 20.5v-9h6v9M9.5 20.5V4h7v6"/><path class="S thin" d="M12 7.2h2M12 10.2h2M5.6 14.5h1.8"/><rect class="F" x="14" y="11.6" width="7" height="5" rx="1.2"/><path class="S" d="M17.5 16.6v4M2.5 20.8h19"/>',
  };
  // couleur du dessin -> contenu SVG autonome (sans feuille de style)
  function glyph(t, ink) {
    return G[t]
      .replace(/class="S fat"/g, 'fill="none" stroke="' + ink + '" stroke-width="2.6" stroke-linecap="round"')
      .replace(/class="S dash"/g, 'fill="none" stroke="' + ink + '" stroke-width="1.8" stroke-linecap="round" stroke-dasharray="2.2 2.6"')
      .replace(/class="S thin"/g, 'fill="none" stroke="' + ink + '" stroke-width="1.3" stroke-linecap="round"')
      .replace(/class="S"/g, 'fill="none" stroke="' + ink + '" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"')
      .replace(/class="F"/g, 'fill="' + ink + '"');
  }
  var OPEN = '<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 48 48">';
  // panneau routier : fond blanc cerclé de rouge, dessin noir
  var SIGN = '<circle cx="24" cy="24" r="20" fill="#fff" stroke="#d6202b" stroke-width="5"/>';
  function radar(t) {
    return OPEN + SIGN + '<g transform="translate(10.56 10.56) scale(1.12)">' + glyph(t, '#16181c') + '</g></svg>';
  }
  function limit(v) {
    var big = String(v).length < 3;
    return OPEN + SIGN + '<text x="24" y="' + (big ? 31.6 : 30.2) + '" text-anchor="middle" font-family="Arial, Helvetica, sans-serif" font-weight="700" font-size="' +
      (big ? 21.5 : 17) + '" fill="#16181c">' + v + '</text></svg>';
  }
  // bouts d'un tronçon et sens de circulation
  var EXTRA = {
    debut: OPEN + '<circle cx="24" cy="24" r="20" fill="#12924f" stroke="#fff" stroke-width="4"/><path d="M19 14.5v19l15-9.5z" fill="#fff"/></svg>',
    fin: OPEN + '<circle cx="24" cy="24" r="20" fill="#16181c" stroke="#fff" stroke-width="4"/><path d="M16 13v23" stroke="#fff" stroke-width="3" stroke-linecap="round"/>' +
      '<path d="M18 14h16v12H18z" fill="#fff"/><path d="M18 14h4v4h-4zM26 14h4v4h-4zM22 18h4v4h-4zM30 18h4v4h-4zM18 22h4v4h-4zM26 22h4v4h-4z" fill="#16181c"/></svg>',
    sens: OPEN + '<path d="M17 12l14 12-14 12" fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  };
  root.RadarIcons = { radar: radar, limit: limit, extra: EXTRA, types: Object.keys(G) };
})(typeof window !== 'undefined' ? window : globalThis);
