# Projectionniste

Appli maison auto-hébergée qui repère, dans une bibliothèque de films `.mkv`, ceux dont la **zone utile Dolby Vision (L5)** ne correspond pas à l'image et fait **griser une bande** en haut et en bas sur certains vidéoprojecteurs.

**Version 0.1.0 : palier 1, lecture seule.** L'appli parcourt le dossier des films, lit pour chaque film HEVC Dolby Vision 8.1 ses zones utiles, et dit lesquels sont « à corriger » ou « à vérifier ». Elle ne modifie, ne déplace et n'efface aucun film : le dossier est monté en lecture seule. La correction (paliers 2 et 3) viendra après qu'on aura vu, sur la vraie bibliothèque, combien de films sont touchés.

## Ce qu'elle fait

- **Parcours** de `FILMS_ROOT` au démarrage, puis une fois par jour, ou à la demande (« Relancer le parcours »). Les dossiers cachés, `#recycle` et `@eaDir`, et les fichiers `… - DV corrige.mkv`, sont ignorés. Un fichier inchangé (chemin, taille, date) n'est pas relu.
- **Analyse**, un film à la fois, à priorité basse :
  1. `ffprobe` : codec, dimensions, configuration Dolby Vision (sans lire le film en entier) ;
  2. `dovi_tool` : lecture de la RPU et export des zones utiles L5 (lecture complète, dans un dossier de travail, jamais à côté du film) ;
  3. décision en français, avec ses raisons : *DV correct*, *à corriger*, *à vérifier*, *sans DV*, *non pris en charge*, *échec d'analyse*.
- **Écrans** : Salle (compteurs par état, film en cours, estimation du palier 2, liste filtrable), À traiter, Connexion, Réglages.

## Installation

Image : `ghcr.io/baloodusudouest/projectionniste` (FastAPI, Svelte 5, Tailwind 4 ; `ffprobe`, `mkvmerge` et `dovi_tool` 2.3.4 dans l'image). Un exemple de service est dans [`docker-compose.yml`](docker-compose.yml), les variables dans [`.env.example`](.env.example). Aucune valeur réelle dans le dépôt.

| Variable | Rôle |
|---|---|
| `MAISON_PASSWORD` | mot de passe commun des applis maison (12 caractères au moins), obligatoire |
| `FILMS_ROOT` | dossier des films, monté en lecture seule au même chemin que dans le lecteur multimédia |
| `MAISON_JETON`, `ANNEAU_CLE` | échanges avec le portail de la maison (facultatifs : porte fermée si vides) |
| `PROJECTIONNISTE_DATA` | dossier de données (défaut `/data`) : base SQLite, fichiers de travail, copies de la base |
| `PROJECTIONNISTE_PORT` | port d'écoute du conteneur (défaut `8109`) |

Le dossier de données doit appartenir à un compte ordinaire (le conteneur refuse de tourner en root).

## Développement

```
pip install -r requirements-dev.txt
cd frontend && npm ci && npx vite build && cd ..
python -m pytest -q
```

Les tests fabriquent de vrais petits fichiers Dolby Vision (ffmpeg avec libx265, `dovi_tool`, `mkvmerge`) ; sans ces outils, ces tests sont sautés. Les tests d'écran demandent Playwright et Chromium.

## Licence et données

Aucune donnée personnelle dans ce dépôt : les films et les noms des tests sont inventés.
