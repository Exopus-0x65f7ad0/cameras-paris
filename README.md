# Caméras de Paris

Carte des sites de vidéoprotection de la Préfecture de police à Paris, avec une estimation de ce que chaque caméra peut voir.

- **Radars :** liste officielle du ministère de l'Intérieur (data.gouv.fr), dans `data/radars.json`. GitHub vérifie chaque jour si une nouvelle liste est parue (`.github/workflows/radars.yml`, `tools/update_radars.py`).
- **Radars tronçons :** `data/troncons.json` donne le début et la fin (© contributeurs OpenStreetMap, ODbL) et le trajet (itinéraire IGN). Il se refait à la main avec `tools/build_troncons.py`.
- **Sources des caméras :** publications officielles uniquement (carte de la Préfecture de 2018, arrêtés de 2019 et du 18 juillet 2023, arrêtés temporaires de 2026).
- **Champ de vision :** calculé à partir des bâtiments, des murs et du relief (OpenStreetMap, IGN BD TOPO et LiDAR HD). Les portées (50 m et 150 m) et la hauteur des caméras (6 m) sont des hypothèses, pas des mesures.
- **Limites :** la dernière liste détaillée trouvée date de juillet 2023 ; environ 200 positions sont approximatives.

## Lancer le site

```
python -m http.server 8765
```

Puis ouvrir http://localhost:8765. C'est un site statique : `render.yaml` permet de le publier sur Render.

## Données

Fond de carte © OpenFreeMap, © OpenMapTiles, données © contributeurs OpenStreetMap (ODbL). Hauteurs et relief : IGN.
Les scripts de calcul et leurs tests sont dans `tools/`.
