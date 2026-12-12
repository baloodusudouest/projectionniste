# Journal des versions

## 0.1.1 — 12 décembre 2026 (plus de bloc « Restaurer » vide ; adresses inconnues : 404)
- **Réglages** (audit « 20 signes » du 12/12/2026) : le bloc « Restaurer les réglages » n'apparaît plus tant que l'appli n'a aucun réglage d'usage (c'était une tuile « à venir », que `format.md` interdit). Le code et `/api/restaurer` restent prêts : le bloc revient avec le premier réglage (`NOMS` dans `Reglages.svelte`). Test d'écran adapté.
- **Garde du socle 0.12.5** (audit « 20 signes » du 12/12/2026) : `/api/…`, `/ha/…` ou `/externe/…` inconnue répond 404 en JSON « Adresse inconnue. » au lieu de la page d'accueil en 200 (l'écran restait sur « Lecture… »). Test `tests/test_adresses_inconnues.py`. **Jamais essayé sur la vraie installation.**

## 0.1.0 — 07/12/2026 — palier 1, lecture seule

Première version, partie du socle des applis maison (0.12.4).

- Parcours de `FILMS_ROOT` (au démarrage, chaque jour, à la demande) : `.mkv` seulement, exclusion des dossiers cachés, `#recycle`, `@eaDir` et des fichiers « - DV corrige » ; signature chemin + taille + date ; un fichier disparu est retiré, sauf si le dossier est illisible ou vide alors que la liste contient des films.
- Analyse d'un film à la fois, dans un fil, priorité basse (`os.nice(19)`, `ionice -c3` si le système l'accepte) : pré-filtre `ffprobe` (codec, dimensions, configuration Dolby Vision), puis `dovi_tool extract-rpu` et `export` des zones utiles L5 dans le dossier de travail des données.
- Décision avec raisons en français : recadré (écart à 16:9 de plus de 1 %) avec L5 non nul, ou L5 asymétrique : à corriger ; plein cadre avec L5 symétrique non nul : à vérifier ; L5 nul : DV correct ; profils 5, 7, 10 et autres que 8 : non pris en charge ; profil 8 autre que 8.1 : à vérifier ; échec d'un outil : échec d'analyse, message masqué.
- Base SQLite (`/data`) : signature, dimensions, codec, profil, images, plages L5 brutes, état, raisons, durée ; une analyse interrompue repart en file au démarrage ; les fichiers de travail sont purgés au démarrage.
- API : `GET /api/films`, `GET /api/resume` (compteurs, film en cours, estimation du palier 2 à 25 min pour 13 Go, versions des outils), `POST /api/parcours`, `/health` public (version, nombres sans titre, tâches, copie de la base).
- Interface : Salle, À traiter, Connexion (« Dossier des films », écran commun), Réglages (versions, lecture seule, « Relancer le parcours », restauration des réglages). Couleur : rouge velours.
- Tâches de fond déclarées dans `maison.TACHES` (parcours quotidien, analyse) ; copie nocturne de la base (`maison.copier_bases`).
- Image : `ffprobe`/`ffmpeg` et `mkvtoolnix` (apt Debian), `dovi_tool` 2.3.4 (somme de contrôle vérifiée) ; démarrage d'essai sur le port 8109 dans le flux de publication, avec test d'écriture refusée dans `FILMS_ROOT`.
- Tests : fichiers Dolby Vision fabriqués, parcours, API, écriture jamais faite dans les films, écrans PC et iPhone.
