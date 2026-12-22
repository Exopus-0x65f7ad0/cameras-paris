# Caméras de Paris

Carte des sites de vidéoprotection de la Préfecture de police à Paris, avec une estimation de ce que chaque caméra peut voir.

- **Radars :** liste officielle du ministère de l'Intérieur (data.gouv.fr), dans `data/radars.json`. Elle ne contient ni les radars de chantier déplaçables ni les voitures-radars.
- **Radars tronçons :** `data/troncons.json` donne le début et la fin (© contributeurs OpenStreetMap, ODbL) et le trajet (itinéraire IGN).
- **Mise à jour automatique :** chaque jour, `.github/workflows/donnees.yml` relance `update_radars.py`, `build_troncons.py` et `update_cameras.py`. Ce dernier lit les nouveaux arrêtés du Bulletin officiel de Paris ; un arrêté ambigu n'est pas ajouté, il est signalé dans les « Issues » du dépôt.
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

`data/fov.js` est dérivé des bâtiments d'OpenStreetMap et `data/troncons.json` de ses radars tronçons : ces deux fichiers sont sous licence ODbL.

## Refaire les données

`pip install -r tools/requirements.txt`, puis dans cet ordre (les arguments sont en tête de chaque script) :

1. **Caméras :** `build_data.py`, `parse_arrete.py` puis `merge_2023.py`, et `add_extra.py`. `merge_gmap.py` est facultatif.
2. **Terrain :** `fetch_buildings.py`, `fetch_walls.py`, `fetch_heights.py`, puis `fetch_relief.py`, qui a besoin de la liste finale des caméras.
3. **Champs de vision :** `build_fov.py`. À relancer dès que `data/cameras.js` change, car les deux fichiers suivent le même ordre.
4. **Tests :** `node tools/test_fov.js data/fov.js` et `python -I tools/test_fov.py`.

## Licence

Le code est sous licence [MIT](LICENSE). Elle ne couvre ni les données (`data/`), qui gardent la licence de leur source, ni MapLibre GL JS (`vendor/`), sous licence BSD à 3 clauses.
