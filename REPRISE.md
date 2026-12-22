# Reprise — Projectionniste

Fichier à lire en premier dans une nouvelle session, et à mettre à jour à chaque fin de session, dans le même commit que le code. Le dossier de cadrage est `docs/dossier.md` (version 0.2 et écarts de construction en fin de fichier).

> **0.8.0 (22 décembre 2026)** : rattrapage du socle 0.18.1 (boutons à bascule, Journal `maintenir`, heure de copie `maison.heure_copie`) ; détail dans `CHANGELOG.md`. Jamais essayé sur la vraie installation.
>
> **0.7.2 (20 décembre 2026)** : bouton du socle 0.17.3 (lien sans pourtour). Jamais essayé sur la vraie installation.
>
> **0.7.1 (20 décembre 2026)** : même origine exigée aussi pour « Vérifier » d'une fiche Connexion (`_meme_origine_des_fiches`, après `monter_services`). Jamais essayé sur la vraie installation.
>
> **0.7.0 (20 décembre 2026), pilote de la charte commune 0.17.0** — interface : composants du socle 0.17.1 (ne pas les modifier ici), violet cinéma `#705dc8`, rail (À traiter en premier, version → changelog), Salle sans tuiles, fiche du film `#/film/<id>` (`lib/FicheFilm.svelte`, `GestesFilm`, `VerdictFilm`, `gestes.js`), À traiter sans tuile vide, Réglages par blocs avec le Journal commun, `tools/controle_boutons.py` en CI, `tests/test_ecran.py` réécrit. Piège : une expression régulière Playwright passe en JavaScript, où `\b` ne connaît pas les lettres accentuées (`\bIgnoré\b` ne trouve jamais rien). À tenir **deux semaines en service** avant d'étendre la charte aux autres applis. — Serveur : socle 0.17.1 (`app/maison.py`, `app/journal.py` signés, copiés par `tools/diffuser_maison.py --journal`), Journal commun (`journal.db`, `/api/journal…`), fiche du film `GET /api/films/{id}`, verdict (`/verdict`), gestes d'un échec d'analyse (`/relancer`, `/ignorer`, `/retelecharger`), `/api/etat`, `/api/changelog`, `GET /api/reglages` → `{"reglages", "noms"}`. Nouveaux modules `app/fiche.py` (fonctions pures : titre affiché, consigne, échec lisible, gestes) et `app/liens.py` (liens Radarr et Plex, gardés 10 min). Détail dans `CHANGELOG.md`. **Jamais essayé sur la vraie installation** : les liens Plex et Radarr, la recherche de remplacement dans Radarr, le délai × 3 d'une vraie analyse, la migration des vraies corrections vers le Journal. L'interface du pilote se construit à part (`frontend/`).
>
> **0.6.0 (19 décembre 2026)** : listes repliables (socle 0.15.0). `Repliable.svelte` copié du socle (ne pas le modifier ici) ; la file de corrections, la liste de la tuile Langue, le journal des corrections et les différences de sauvegarde y vivent (replié au-delà de 5 éléments, aucune mémoire). Détail dans `CHANGELOG.md`. **Jamais essayé sur la vraie installation** : l'affichage sur PC et iPhone réels.
>
> **0.5.2 (13 décembre 2026)** : tolérance du son et des sous-titres à 5 ms (2 ms constatés sur *Last Action Hero* et *The Mandalorian and Grogu*), la raison donne l'écart le plus grand ; rattrapage unique des films refusés à 2–5 ms et des corrections arrêtées. **Jamais essayé sur la vraie installation.**
>
> **0.5.1 (13 décembre 2026)** : correctif du faux « Contrôle rouge : les images ou le son diffèrent » qui refusait tous les vrais films (pistes TrueHD : horodatages recalculés à 1 ms près par mkvmerge, entrelacement changé). Comparaison des empreintes piste par piste, raison précise (piste, paquet) ; rattrapage unique des films refusés à tort. **Jamais essayé sur la vraie installation.**
>
> **0.5.0 (13 décembre 2026)** : file de corrections (ajout à la suite pendant une correction, un par un dans l'ordre), correction automatique en option (éteinte par défaut), « Tout ajouter à la file », échec d'un film sans blocage, pause de la file sur refus général ou lecture Plex. **Jamais essayé sur la vraie installation.**
>
> **0.4.0 (13 décembre 2026)** : contrat 4, l'Anneau lit les nombres « À traiter » (`/api/maison/a-traiter`) et ouvre l'appli sur la tuile. **Jamais essayé sur la vraie installation.**
>
> **0.3.0 (12 décembre 2026)** : contrôle de la langue à l'import (webhook de Radarr) : VFQ seul écarté (liste noire, fichier dans la corbeille de Radarr), VO française en VFQ → sous-titres par Bazarr, stock signalé, équipes fautives proposées puis exclues du format « MULTi présumé VFF » sur bouton. Construite en parallèle de la 0.2.0, pas encore déployée (choix du propriétaire). **Jamais essayé sur la vraie installation.**
>
> **0.2.0 (12 décembre 2026)** : classement fiable (tolérance 2 px, Sans DV d'abord, mesure des bandes, échecs nommés) et palier 2 (bouton « Corriger… », lien dur dans `#recycle` + `os.replace`, Plex). Au premier démarrage, environ 1 500 films repartent en file (règles changées) : la plupart en quelques secondes (ffprobe), environ 75 avec lecture complète et mesure. **Jamais essayé sur la vraie installation.**
>
> **0.1.1 (12 décembre 2026)** : bloc « Restaurer » masqué tant qu'il n'y a aucun réglage d'usage ; garde du socle 0.12.5, une adresse `/api`, `/ha`, `/externe` inconnue répond 404 (audit « 20 signes »). Jamais essayé sur la vraie installation.

## État (13/12/2026) — 0.5.0 : file de corrections et correction automatique

Dossier : `docs/dossier.md` § H. `app/base.py` : table `file_corrections` et méthodes `file_*`, `a_corriger_hors_file`, `noter_sortie_file`. `app/correction.py` : `Atelier` réécrit (le reste du module est inchangé) : `prochain()` (vérifications sans écriture : refus généraux → pause, film disparu / changé / plus à corriger → sorti, lecture Plex ou Plex muet → pause, place → sorti), travailleur asyncio `_travailler` (lancé par `signaler()`, depuis la boucle ou un fil ; au démarrage si la file n'est pas vide et les tâches de fond actives), `executer` sans blocage après un échec, `file_active()` = pause de l'analyse. `app/analyse.py` : `Moteur.apres_analyse` (film devenu « à corriger »). `app/main.py` : réglage `corriger_auto`, branchements dans `cycle`, routes `/api/file/tout`, `/api/file/{id}/retirer`, `corrections.file` dans `/api/resume`, `occupe` et `file_position` dans `/api/films`. Écran : `FileCorrections.svelte`, `ToutAjouter.svelte`, `CorrectionFilm.svelte`, Réglages (interrupteur). 302 tests (60 sautés en local sans dovi_tool ni mkvmerge : la CI les lance). Jamais essayé sur la vraie installation.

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

00. **0.5.2** : mettre à jour l'image sur le NAS (une correction en cours est annulée sans dégât et rattrapée). Au premier démarrage, les films refusés à tort (son décalé de 5 ms au plus, corrections arrêtées) redeviennent « à corriger » tout seuls, une fois. Corriger d'abord un seul petit film, contrôle sur le Valerion, puis « Tout ajouter à la file ». Un nouveau refus donne l'écart le plus grand : au-delà de 5 ms, me le transmettre.
0. **Déployer 0.2.0 à 0.5.0 ensemble** (la 0.4.0 et la 0.5.0 n'ajoutent aucune variable ; la correction automatique est éteinte au premier démarrage) : stack (note `homelab yml` du coffre) avec les six variables `PROJECTIONNISTE_RADARR_*` et `PROJECTIONNISTE_BAZARR_*` ; dans Radarr, « Settings › Connect › + › Webhook » : URL `http://<NAS>:8109/externe/radarr`, méthode POST, « On Import » et « On Upgrade », identifiant au choix, mot de passe = `PROJECTIONNISTE_RADARR_WEBHOOK_JETON` ; bouton « Test » (attendu : 200). Bazarr était injoignable le 12/12/2026 : vérifier qu'il tourne.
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
- Aucun réglage d'usage au palier 1 ; sauvegarde de l'Anneau et « Restaurer » branchées sur une liste vide. 0.5.0 : premier réglage, `corriger_auto` (sans variable de stack).
- 0.5.0 : le bouton de l'écran refuse tout de suite sur un refus général (lecture seule, corbeille, Plex non réglé) ; l'ajout automatique, lui, entre dans la file, qui se met en pause. Un film « échec de correction » ne revient pas dans la file (ni « Tout ajouter ») : rien ne le remet « à corriger » hors d'une nouvelle analyse.
- 0.5.0 : l'analyse attend tant que la file avance (pas seulement pendant une correction), pour que la file passe d'un film à l'autre sans qu'une analyse longue s'intercale ; elle reprend pendant une pause de la file.
- Service de Connexion `dossier-films` : à inscrire dans la liste fermée du coffre (Format — 9 Fiches Connexion).
- ~~Copie nocturne de la base à 02:30 : `maison.HEURES_COPIE` (socle) ne connaît pas Projectionniste, un créneau doit y être réservé (`app/main.py`, `HEURE_COPIE`).~~ Réglé en 0.8.0 : 02:35, heure réservée par le socle.
- Couleur : rouge velours `#a11734` (à ajouter au tableau de `docs/format.md` du socle).
- Versions apt de ffmpeg et mkvtoolnix **non figées** (arguments `FFMPEG_APT_VERSION` et `MKVTOOLNIX_APT_VERSION` du Dockerfile, vides) : elles sont celles de l'image Debian à la construction, affichées dans les journaux et dans Réglages. dovi_tool 2.3.4 est figé avec sa somme SHA-256.

## Relecture 0.7.0 : à savoir (serveur)
- Contrôle d'origine : middleware `garde` (toute écriture sous `/api/` sauf `/api/connexion`). Lecture seule : double refus, route puis `Radarr.garde_ecriture` (branché dans `main`).
- Reprise au démarrage : `correction.reprendre(..., noter=_noter_reprise)` ; « original à remettre à la main » est gardé dans `meta.originaux_a_remettre` (filtré par existence du fichier), tuile `original-a-remettre`, clé `originaux_a_remettre` de `/api/resume`.
- Liens : `DELAI_LIEN_S` = 3 s, calcul poursuivi en arrière-plan ; Radarr : lecture limitée (16 Mo, 256 Mo pour la liste), recherche ciblée `?tmdbId=` (dossier `{tmdb-N}`), échec gardé 10 min. Le lien Plex suppose que Plex voit les films au même chemin que l'appli.
- Verdict : `signature` facultative (409 si changée) ; « bon » remet `ignore` à 0 ; verdict gardé tant que la signature du fichier ne change pas.
- **Pas fait (U9)** : lancer l'analyse dès l'import signalé par le webhook de Radarr (le contrôleur ne traite que la langue : pas simple). Le message dit donc que l'analyse repart au prochain parcours (une fois par jour) ou avec « Relancer le parcours ». À reprendre pour un retour immédiat.

## État (20/12/2026) — 0.7.0 : pilote, partie serveur

- **Journal** : `app/main.py` `_noter(...)` écrit une ligne ; une ligne qui parle d'un film porte `{"film": id}` dans `apres` (l'historique de la fiche les relit par `json_extract`). Origines : `ecran`, `automatique`, `externe`. Annuleurs : `reglage` (réglages et restauration), `verdict`, `ignorer` (`_defaire_changement_film`, « seulement si inchangé » par `Base.changer_si`). Ne jamais mettre de valeur secrète ni de chemin dans `avant`, `apres` ou une phrase. L'ancienne table `corrections` est reprise correction par correction (clé `correction-<id>`, `journal.migrer`, plus de marque globale ; la file écrit la clé via `Atelier.marquer`). `journal.migrer` ne porte pas `{"film": id}` : ces lignes n'apparaissent pas dans l'historique d'une fiche.
- **Fiche** : `app/fiche.py` est pur (aucune lecture de fichier ni de réseau) ; les liens vivent dans `app/liens.py` (`Annuaire`, un par processus, `ETAT["annuaire"]`). `Atelier.noter` et `Controleur.noter` sont les crochets du Journal (branchés dans `cycle`).
- **Ignorer** : seulement un échec d'analyse ou un film « à vérifier » ; un film ignoré sort de `a_traiter` (résumé, contrat 4, `/health`) mais pas de `compteurs` (stock de la Salle). Une nouvelle analyse remet le verdict, le délai × 3 et (hors échec ou « à vérifier ») l'ignoré à zéro.
- **Lecture seule** : seul `retelecharger` est refusé (écriture chez Radarr) ; verdict, relance, ignorer, réglages restent permis.
- Les routes POST de gestes exigent un corps JSON (`{}` au minimum), comme `/api/file/…` : `_meme_origine`.

## Pièges

- **Échec de correction sans retour** : un film « échec de correction » ne revient dans la file que si son fichier change (nouvelle analyse). La 0.5.1 a dû rattraper les faux refus par une migration unique (`rattrapage_0_5_1`) ; un bouton « Réessayer » reste à décider.
- **Empreintes (0.5.1)** : ne jamais comparer deux framemd5 ligne à ligne : l'entrelacement des pistes change au remultiplexage, et mkvmerge recalcule les horodatages TrueHD (1 ms d'écart, contenu identique). On compare piste par piste (`_comparer_empreintes`), vidéo exacte, son et sous-titres à 5 ms (0.5.2 ; 2 ms constatés en vrai). Un film de test doit avoir les pistes des vrais films (TrueHD) : `film_complet(..., truehd=True)`.

- **File (0.5.0)** : le travailleur vit dans la boucle de l'appli (`Atelier.brancher`) ; depuis un fil (fin d'analyse), toujours passer par `signaler()` (`call_soon_threadsafe`). Les tests de la file remplacent `correction.corriger` par une fausse correction (`tests/test_file.py`) et mettent `atelier.periode_s` à 0,2 s. Le test d'écran qui met un film en file l'en retire à la fin (serveur partagé) ; tant qu'un film est en file, les autres fiches disent « Ajouter à la file » au lieu de « Corriger… ».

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
