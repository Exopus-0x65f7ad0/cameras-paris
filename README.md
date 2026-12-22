<div align="center">

<img src="icon-180.png" width="88" alt="">

# Caméras de Paris

**Les caméras de police de Paris, ce que chacune peut voir, et les radars de toute la France.**

[![Tests](https://github.com/Exopus-0x65f7ad0/cameras-paris/actions/workflows/tests.yml/badge.svg)](https://github.com/Exopus-0x65f7ad0/cameras-paris/actions/workflows/tests.yml)
[![Mise à jour des données](https://github.com/Exopus-0x65f7ad0/cameras-paris/actions/workflows/donnees.yml/badge.svg)](https://github.com/Exopus-0x65f7ad0/cameras-paris/actions/workflows/donnees.yml)
[![Licence MIT](https://img.shields.io/badge/licence-MIT-blue)](LICENSE)

### [Ouvrir la carte](https://anti-pv.onrender.com)

<img src="docs/carte.jpg" alt="Carte du centre de Paris : caméras et zones visibles" width="860">

</div>

## Ce que montre la carte

| Filtre | Nombre | Contenu |
|---|---:|---|
| Vidéo-verbalisation | 959 | Caméras de la Préfecture ouvertes aux agents de la Ville, qui s'en servent pour verbaliser |
| Police | 517 | Autres caméras de la Préfecture de police |
| Radars | 3 309 | Radars fixes officiels de toute la France |
| Temporaires | 5 | Caméras autorisées pour une durée limitée |
| Hors Paris | 58 | Sites situés hors de la ville |
| Retirées | 11 | Sites abandonnés ou absents de la dernière liste, en gris |

*Nombres relevés le 22 décembre 2026. La carte affiche toujours les nombres à jour.*

## Fonctions

- **Zone visible de chaque caméra**, arrêtée par les murs, les bâtiments et le relief.
- **Recherche d'adresse** dans toute la France, avec un point posé à l'endroit exact.
- **Suivi GPS** : caméra la plus proche, nombre de caméras qui te voient, distance parcourue. Ta position reste dans ton navigateur.
- **Radars** : un logo par type, la vitesse limite quand elle est connue, et le trajet entre le début et la fin des radars tronçons.
- **Thème clair ou sombre**, sur ordinateur et sur téléphone (vérifié aux tailles de l'iPhone 14 à l'iPhone 17 Pro Max).

<table>
<tr>
<td align="center"><img src="docs/fiche.jpg" width="200" alt="Fiche d'une caméra"><br>Fiche d'une caméra</td>
<td align="center"><img src="docs/adresse.jpg" width="200" alt="Adresse cherchée"><br>Adresse cherchée</td>
<td align="center"><img src="docs/france.jpg" width="200" alt="Radars de France"><br>Radars de France</td>
<td align="center"><img src="docs/sombre.jpg" width="200" alt="Thème sombre"><br>Thème sombre</td>
</tr>
</table>

## Mise à jour automatique

```mermaid
flowchart LR
  A[Sources officielles<br>et OpenStreetMap] --> B[GitHub Actions]
  B -->|données changées| C[Commit dans data/]
  C --> D[Render republie le site]
```

| Données | Fréquence | Source |
|---|---|---|
| Radars | chaque jour | Ministère de l'Intérieur, data.gouv.fr |
| Début, fin et trajet des radars tronçons | chaque semaine | OpenStreetMap et itinéraires IGN |
| Nouvelles caméras autorisées | chaque jour | Arrêtés du Bulletin officiel de la Ville de Paris |
| Zone visible des nouvelles caméras | chaque jour, s'il y en a | OpenStreetMap et IGN |
| Zone visible de toutes les caméras | chaque mois | OpenStreetMap et IGN |
| Fond de carte et adresses | en direct | OpenFreeMap et IGN |

Garde-fous :

- Une source en panne ne bloque pas les autres : ses données de la veille restent en place.
- Un arrêté ambigu n'est jamais ajouté seul. Il est signalé dans les [Issues](https://github.com/Exopus-0x65f7ad0/cameras-paris/issues), comme une nouvelle version de la carte de la Préfecture.
- Le recalcul mensuel est refusé s'il s'écarte trop du précédent.

Pour lancer une mise à jour à la main : onglet **Actions**, choisir la tâche, puis **Run workflow**.

## Calcul de la zone visible

1. **Obstacles** : bâtiments et murs d'OpenStreetMap, hauteurs de la BD TOPO, relief et hauteurs laser du LiDAR HD.
2. **Position** : une caméra placée dans une façade est ramenée côté rue.
3. **Rayons** : un rayon vers chaque angle de mur donne le contour exact de ce qui est visible.
4. **Obstacles bas** : ils cachent seulement leur emprise et l'ombre derrière eux.
5. **Portées** : foncé jusqu'à 50 m (identification), clair jusqu'à 150 m (détection).

## Limites

- Les portées et la hauteur des caméras (6 m) sont des **hypothèses**, pas des mesures.
- La zone montre ce qu'une caméra orientable *peut* voir, pas la direction où elle regarde.
- La dernière liste détaillée trouvée date de **juillet 2023**, et environ 200 positions sont approximatives.
- Un site porte souvent plusieurs caméras.
- Les radars de chantier déplaçables et les voitures-radars manquent : la liste officielle ne les contient pas.
- Seule une partie des radars tronçons a un début et une fin reliés.

## Lancer le site chez soi

```
git clone https://github.com/Exopus-0x65f7ad0/cameras-paris.git
cd cameras-paris
python -m http.server 8765
```

Puis ouvrir <http://localhost:8765>. Le site est statique : rien à compiler, aucune clé à fournir.

## Organisation

| Chemin | Rôle |
|---|---|
| `index.html`, `css/`, `js/` | Le site |
| `data/` | Les données affichées |
| `tools/` | Téléchargement, calcul et tests (Python 3.12 et Node 20) |
| `.github/workflows/` | Mises à jour et tests automatiques |
| `vendor/` | MapLibre GL JS 5.6.0 |

<details>
<summary><b>Refaire toutes les données</b></summary>

`pip install -r tools/requirements.txt`, puis dans cet ordre (les arguments sont en tête de chaque script) :

1. **Caméras** : `build_data.py`, `parse_arrete.py`, `merge_2023.py`, puis `add_extra.py`. `merge_gmap.py` est facultatif.
2. **Terrain** : `fetch_osm.py`, `fetch_heights.py`, puis `fetch_relief.py`.
3. **Zones visibles** : `build_fov.py`, à relancer dès que `data/cameras.js` change, car les deux fichiers suivent le même ordre.
4. **Radars** : `update_radars.py`, puis `build_troncons.py`.
5. **Tests** : `node tools/test_fov.js data/fov.js data/cameras.js data/nouvelles.js` et `python -I tools/test_fov.py`.

</details>

## Sources et licences

- **Caméras** : publications officielles uniquement, soit la carte de la Préfecture de police (2018), les arrêtés du 24 janvier 2019 et du 18 juillet 2023, et les arrêtés temporaires.
- **Radars** : ministère de l'Intérieur, data.gouv.fr.
- **Hauteurs, relief, itinéraires et adresses** : IGN, Géoplateforme.
- **Bâtiments et murs** : © contributeurs OpenStreetMap, extrait quotidien de Geofabrik.
- **Fond de carte** : © OpenFreeMap, © OpenMapTiles, © contributeurs OpenStreetMap.

Le code est sous licence [MIT](LICENSE). Elle ne couvre pas les données, qui gardent la licence de leur source : `data/fov.js` et `data/troncons.json` sont dérivés d'OpenStreetMap, donc sous licence ODbL. MapLibre GL JS est sous licence BSD à 3 clauses.
