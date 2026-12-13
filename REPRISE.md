# Reprise — Projectionniste

Fichier à lire en premier dans une nouvelle session, et à mettre à jour à chaque fin de session, dans le même commit que le code. Le dossier de cadrage est `docs/dossier.md` (version 0.2 et écarts de construction en fin de fichier).

> **0.4.0 (13 décembre 2026)** : contrat 4, l'Anneau lit les nombres « À traiter » (`/api/maison/a-traiter`) et ouvre l'appli sur la tuile. **Jamais essayé sur la vraie installation.**
>
> **0.3.0 (12 décembre 2026)** : contrôle de la langue à l'import (webhook de Radarr) : VFQ seul écarté (liste noire, fichier dans la corbeille de Radarr), VO française en VFQ → sous-titres par Bazarr, stock signalé, équipes fautives proposées puis exclues du format « MULTi présumé VFF » sur bouton. Construite en parallèle de la 0.2.0, pas encore déployée (choix du propriétaire). **Jamais essayé sur la vraie installation.**
>
> **0.2.0 (12 décembre 2026)** : classement fiable (tolérance 2 px, Sans DV d'abord, mesure des bandes, échecs nommés) et palier 2 (bouton « Corriger… », lien dur dans `#recycle` + `os.replace`, Plex). Au premier démarrage, environ 1 500 films repartent en file (règles changées) : la plupart en quelques secondes (ffprobe), environ 75 avec lecture complète et mesure. **Jamais essayé sur la vraie installation.**
>
> **0.1.1 (12 décembre 2026)** : bloc « Restaurer » masqué tant qu'il n'y a aucun réglage d'usage ; garde du socle 0.12.5, une adresse `/api`, `/ha`, `/externe` inconnue répond 404 (audit « 20 signes »). Jamais essayé sur la vraie installation.

## État (13/12/2026) — 0.4.0 : contrat 4, « À traiter » lu par l'Anneau

`maison.py` 0.12.0 (socle 0.14.0). `app/main.py` : `_tuiles_a_traiter()` (même calcul que `/api/resume`), `A_TRAITER = maison.monter_a_traiter(...)` après `monter_services`, middleware qui appelle `A_TRAITER.oublier()` après tout POST/PUT/PATCH/DELETE réussi. Écran : `id` sur chaque tuile de `ATraiter.svelte` et `LangueTraiter.svelte`, `AllerALaTuile` dans `ATraiter.svelte`, routeur de `App.svelte` coupé au premier « ? ». Une tuile ajoutée à l'écran doit l'être aussi dans `_tuiles_a_traiter` (même id). **Jamais essayé sur la vraie installation.**

## État (12/12/2026) — 0.3.0 : contrôle de la langue

`app/langue.py` (règles pures + lecture des pistes par mkvmerge -J), `app/radarr.py` et `app/bazarr.py` (clients, clé en en-tête), `app/vfq.py` (`Controleur` : file des contrôles d'import, gardée en base ; lecture du stock ; exclusion d'équipe). Tables `langues`, `controles`, `equipes_exclues`. Webhook `/externe/radarr`. Écran : `frontend/src/lib/LangueTraiter.svelte` dans À traiter. 274 tests verts en local (45 sautés sans dovi_tool ni x265 : la CI les lance).

## État (12/12/2026) — 0.2.0 : palier 2

`app/correction.py` (seul module qui écrit dans les films : dossier caché `.projectionniste`, lien dans `#recycle`, `os.replace`), `app/plex.py` (lecture en cours, actualisation). Classement et mesure dans `app/regles.py` (`decider`, `decider_avec_mesure`) et `app/outils.py` (`mesurer_bandes`). 227 tests verts en local.

## État (07/12/2026) — 0.1.0 : palier 1, lecture seule

Partie du socle 0.12.4. Parcours de `FILMS_ROOT`, analyse (ffprobe puis dovi_tool), rapport, écrans Salle, À traiter, Connexion, Réglages. 179 tests verts en local (un sauté en root : sous-dossier illisible, qui tourne en CI). **Jamais essayé sur la vraie installation** : ni l'image Docker (pas de démon pour la construire à l'écriture de cette version), ni les films réels, ni la durée réelle d'analyse sur le NAS, ni `ionice` sous DSM, ni l'ordre de grandeur de la RPU extraite d'un gros film.

## Où est quoi

- `app/regles.py` : décision (pure) ; `app/outils.py` : ffprobe, dovi_tool, versions, priorité basse ; `app/analyse.py` : analyse d'un film et `Moteur` (parcours quotidien, boucle d'analyse) ; `app/parcours.py` : liste des `.mkv` et exclusions ; `app/base.py` : SQLite ; `app/main.py` : routes. `app/maison.py`, `app/auth.py` et `frontend/src/lib/services/` sont communs et signés : ne pas les retoucher ici.
- `tests/fabrique.py` fabrique de vrais petits fichiers Dolby Vision (x265, `dovi_tool generate`, `inject-rpu`, mkvmerge). `tests/test_ecriture.py` prouve que rien n'est écrit sous `FILMS_ROOT`.

## Prochaine étape

0. **Déployer 0.2.0 et 0.3.0 ensemble** : stack (note `homelab yml` du coffre) avec les six variables `PROJECTIONNISTE_RADARR_*` et `PROJECTIONNISTE_BAZARR_*` ; dans Radarr, « Settings › Connect › + › Webhook » : URL `http://<NAS>:8109/externe/radarr`, méthode POST, « On Import » et « On Upgrade », identifiant au choix, mot de passe = `PROJECTIONNISTE_RADARR_WEBHOOK_JETON` ; bouton « Test » (attendu : 200). Bazarr était injoignable le 12/12/2026 : vérifier qu'il tourne.
1. Stack : retirer `:ro` du montage des films, ajouter `PROJECTIONNISTE_PLEX_URL` et `PROJECTIONNISTE_PLEX_JETON` (note `homelab yml` du coffre), vérifier que la corbeille du dossier partagé Films est activée et que `#recycle` existe.
2. Laisser finir la nouvelle analyse, relire « à corriger » (attendu : une poignée de vrais cas) et « à vérifier ».
3. Première correction sur un petit film « à corriger », contrôle sur le Valerion, « Vu au projecteur ». Dix films vus = condition du palier 3.
4. Palier 3 (webhook Radarr, continu) : chantier suivant.

## Décisions prises en construisant (à valider)

- ffprobe, pas `mkvmerge -J`, pour le pré-filtre (mkvmerge n'expose pas la configuration Dolby Vision).
- Tout profil autre que 8 est « non pris en charge » ; profil 8 avec couche d'amélioration aussi ; 8.2 et 8.4 « à vérifier ».
- Les échecs d'analyse ne sont relus qu'au bouton « Relancer le parcours », pas chaque nuit.
- Un parcours ne retire rien si la racine est illisible, vide alors qu'on connaît des films (volume non monté), ou si un sous-dossier n'a pas pu être lu.
- Lecture seule toujours vraie au palier 1 : `PROJECTIONNISTE_LECTURE_SEULE` est sans effet avant le palier 2.
- Aucun réglage d'usage au palier 1 ; sauvegarde de l'Anneau et « Restaurer » branchées sur une liste vide.
- Service de Connexion `dossier-films` : à inscrire dans la liste fermée du coffre (Format — 9 Fiches Connexion).
- Copie nocturne de la base à 02:30 : `maison.HEURES_COPIE` (socle) ne connaît pas Projectionniste, un créneau doit y être réservé (`app/main.py`, `HEURE_COPIE`).
- Couleur : rouge velours `#a11734` (à ajouter au tableau de `docs/format.md` du socle).
- Versions apt de ffmpeg et mkvtoolnix **non figées** (arguments `FFMPEG_APT_VERSION` et `MKVTOOLNIX_APT_VERSION` du Dockerfile, vides) : elles sont celles de l'image Debian à la construction, affichées dans les journaux et dans Réglages. dovi_tool 2.3.4 est figé avec sa somme SHA-256.

## Pièges

- **Langue** : ffprobe ne donne pas l'étiquette IETF (`fr-CA`) : `mkvmerge -J` d'abord. Le composant commun « Connexion » passe en tuiles au-delà de 3 services : la fiche s'ouvre d'un clic (tests d'écran adaptés).
- **Radarr** : `POST /history/failed/{id}` prend l'id de l'évènement « grabbed » (même `downloadId`), pas celui de l'import. Un import manuel n'a pas de « grabbed » : signalé seulement.

- **Correction** : jamais `rename` puis `replace` (fenêtre sans fichier) : lien dur dans la corbeille, puis `os.replace`. `inject-rpu` ajoute des AUD par défaut : `--no-add-aud`, et framemd5 avec `filter_units=remove_types=35|62`. `mkvextract timestamps_v2` écrit une ligne de plus que d'images (fin de la dernière) : le nombre d'images se compte dans le framemd5. dts et durée de paquet changent au remultiplexage : on compare piste, pts, taille, empreinte.
- **Mesure** : dans les tests (films de 24 images), `outils.IMAGES_MESURE` est mis à 1, sinon la fenêtre déborde sur la plage suivante.

- **Un fichier ne se lit jamais en entier par le pré-filtre** : seul `dovi_tool extract-rpu` lit tout le fichier (environ 3 min pour 13 Go mesuré par la sonde, 25 min de travail complet avec la correction). Il tourne à priorité basse et un film à la fois.
- **`dovi_tool` écrit dans le dossier de travail** `<données>/travail/film-…`, jamais à côté du film (`FILMS_ROOT` est en lecture seule). Effacé après chaque film, purgé au démarrage.
- **Root contourne les droits** : le test d'écriture refusée relance l'analyse comme `nobody` quand la suite tourne en root ; en CI le compte n'est pas root.
- **Le registre `main.SERVICES` est global au module** : les tests le vident entre deux démarrages (`tests/aides.py`), sinon un résultat « répond » de 30 s reste d'un test à l'autre.
- **Un test d'écran qui change l'état de la démonstration le remet** (le serveur est partagé entre PC et iPhone) : « Relancer le parcours » remet en file l'échec d'analyse de la démonstration.
- `maison.TACHES` et la dernière copie vivent en mémoire : jamais `--workers` > 1 dans uvicorn.
- Les fichiers creux (`os.truncate`) donnent aux films de démonstration leur taille sans l'espace disque.
- La version est écrite dans `app/__init__.py`, `frontend/package.json` (et `package-lock.json`) et le texte du test d'écran (« Projectionniste 0.1.0 ») ; les chercher tous.
