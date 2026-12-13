# Journal des versions

## 0.4.0 — 13 décembre 2026 (contrat 4 : nombres « À traiter » lus par l'Anneau ; maison.py 0.12.0)
- **Socle** : `app/maison.py` 0.12.0 (fonctions ajoutées : `monter_a_traiter`, `ATraiter`, `tuiles_a_traiter`) et `AllerALaTuile.svelte` recopiés par `diffuser_maison.py`.
- **`GET /api/maison/a-traiter`** (session ou `ANNEAU_CLE`, jamais le jeton commun) : même calcul que l'écran (`/api/resume`), gardé 60 s, recalculé après tout geste d'écriture réussi (POST, PUT, PATCH, DELETE, y compris le webhook de Radarr). Tuiles publiées : « À corriger », « Échecs de correction », « À vérifier », « Échecs d'analyse », « À regarder » (Langue), « Équipes à exclure » (Langue). Non publiées, parce qu'elles informent sans rien attendre : « VFQ écartés », « VFQ dans le stock ».
- **Écran « À traiter »** : chaque tuile porte son `id` (`a-corriger`, `echec-correction`, `a-verifier`, `echec-analyse`, `langue-signale`, `langue-equipes`) ; `#/a-traiter?tuile=<id>` ouvre l'écran, défile jusqu'à la tuile et ouvre sa liste. Le routeur ignore ce qui suit « ? ».
- Tests : `tests/test_a_traiter.py` (accès, ids, nombres égaux à ceux de l'écran, geste puis lecture neuve) et ouverture sur une tuile dans `tests/test_ecran.py`. **Jamais essayé sur la vraie installation.**

## 0.3.0 — 12 décembre 2026 (contrôle de la langue à l'import)
Dossier de l'évolution : `docs/dossier.md`, section « 0.3.0 » en fin de fichier.
- **Webhook de Radarr** `POST /externe/radarr` (« Connect › Webhook », On Import et On Upgrade) : identifiant libre, mot de passe = `PROJECTIONNISTE_RADARR_WEBHOOK_JETON` (Basic, ou Bearer) ; vide ou moins de 16 caractères : porte fermée (404) ; jamais de jeton dans l'adresse. « Test » et les autres évènements sont ignorés (200). Chaque import ouvre un contrôle en base, repris au redémarrage.
- **Langue des pistes** (`app/langue.py`) : `mkvmerge -J` (étiquette IETF), ffprobe pour les autres formats. `fr-CA` ou titre VFQ/Québec/Canadien = québécois ; `fr-FR`, titre VFF/TrueFrench, ou piste française sans précision = VFF ; VFF + VFQ = VFF.
- **VFQ seul** sur un film qui n'est pas de VO française : sortie marquée en échec chez Radarr (liste noire ; Radarr relance la recherche, sinon Projectionniste la demande), fichier supprimé par Radarr (corbeille de Radarr exigée). Garde-fous : lecture seule, 3 écarts au plus par film, corbeille de Radarr désactivée, sortie introuvable (import manuel), fichier invisible 10 min après l'import → signalé seulement.
- **VO française en VFQ** : jamais supprimée ; sous-titres français complets demandés à Bazarr (`PATCH /api/movies/subtitles`) s'il n'y en a ni dans le fichier ni à côté ; nouvel essai jusqu'à 1 h si Bazarr ne connaît pas encore le film.
- **Équipes de sortie** : à 2 sorties écartées, l'équipe est proposée ; le bouton « Exclure dans Radarr » ajoute une condition « Équipes exclues (Projectionniste) » au format « MULTi présumé VFF » (copie du format gardée dans les données, relecture après écriture).
- **Stock** : langue de chaque film lue en tâche de fond (en-têtes seulement), signalée, jamais supprimée.
- **Écrans** : À traiter › Langue (VFQ écartés, À regarder, VFQ dans le stock, Équipes à exclure) ; Connexion : fiches Radarr (alerte si la corbeille est désactivée ou si Radarr cesse de suivre les films supprimés) et Bazarr. `/health` : `vfq_ecartes`, `vfq_stock`.
- Variables : `PROJECTIONNISTE_RADARR_URL`, `PROJECTIONNISTE_RADARR_JETON`, `PROJECTIONNISTE_RADARR_RACINE`, `PROJECTIONNISTE_RADARR_WEBHOOK_JETON`, `PROJECTIONNISTE_BAZARR_URL`, `PROJECTIONNISTE_BAZARR_JETON`.
- Tests : 274 (faux Radarr et faux Bazarr, vrais petits fichiers .mkv à pistes fr-CA / fr-FR, écrans PC et iPhone). **Jamais essayé sur la vraie installation.**

## 0.2.0 — 12 décembre 2026 (classement fiable et palier 2 : correction sur bouton)
Avenant du dossier (`docs/dossier.md`, fin de fichier), cadré sur le rapport réel de la 0.1.1 et attaqué par Ultron.
- **Classement** : tolérance de 2 px (un écart de 1 px entre haut et bas n'est plus « à corriger ») ; présence du DV lue avant le codec (un H.264, VC-1, AV1… sans DV est « Sans DV », plus « non pris en charge ») ; DV annoncé sans RPU = Sans DV ; ffprobe en échec : second essai par `mkvmerge -J` ; fichier abîmé : « Fichier illisible ou mal formé : à retélécharger » ; délai de dovi_tool selon la taille (3 min par Go, 30 min au moins, au lieu de 6 h fixes).
- **Mesure des bandes** (ffmpeg `cropdetect`, 20 instants + le milieu de chaque plage L5, médiane de 12 images, scènes sombres écartées) pour les films que les règles donnent « à corriger » ou « à vérifier » : la zone utile dépasse la bande mesurée de plus de 16 px → à corriger ; sinon DV correct ; moins de 5 mesures → état des règles gardé.
- **Version des règles** en base : au premier démarrage de la 0.2.0, « à corriger », « à vérifier », « échec » et « non pris en charge » d'un codec autre que HEVC repartent en file.
- **Palier 2** : bouton « Corriger… » (confirmation : taille, durée, place libre, ou raisons du refus). Dossier de travail caché sous `FILMS_ROOT`, RPU à zone utile nulle, réinjection sans AUD, remultiplexage avec les horodatages d'origine, contrôles (mkvmerge -J, framemd5 sans NAL 35/62, RPU relue identique, L5 à zéro, résumé DV, nombre d'images), puis lien dur de l'original dans `#recycle` et `os.replace` atomique (jamais d'instant sans fichier), mode et propriétaire recopiés, date du lien mise au jour, actualisation de Plex. Reprise au démarrage d'une correction interrompue. Blocage après un échec jusqu'à « Réarmer les corrections ». « Vu au projecteur » et compteur n / 10.
- **Plex** : `PROJECTIONNISTE_PLEX_URL` et `PROJECTIONNISTE_PLEX_JETON` (jeton en en-tête) ; refus pendant une lecture ; fiche Connexion « Plex ».
- **Lecture seule** par `PROJECTIONNISTE_LECTURE_SEULE` (ou `MAISON_LECTURE_SEULE`) ; le dossier des films n'est plus monté en `:ro`.
- **Écrans** : Salle (tuile « Corrigés », bloc « Corrections », à traiter d'abord avec « Tous les états »), À traiter (tuile « Échecs de correction »), Réglages (écriture, réarmement, journal des corrections). Estimation à 45 min pour 13 Go.
- Tests : 227 (fichiers DV fabriqués avec vraies bandes noires et format variable, correction complète avec son, sous-titres et chapitre, refus, crash au remplacement et reprise, faux Plex, garde du bouton). **Jamais essayé sur la vraie installation.**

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
