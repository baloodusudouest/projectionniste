# Projectionniste — dossier (version 0.2, après Ultron et le Conseil, 07/12/2026)

> Copie du dossier de cadrage, sans les titres réels des films (remplacés par « film recadré témoin » et « film à format variable témoin »). Les écarts de la construction du palier 1 sont en fin de document.

Mode VisionQuest : **Complet**. Cadrage le 06/12/2026, porte 1 le 06/12, Ultron (statut orange) et Conseil le 07/12, **porte 2 validée le 07/12/2026 : construction en trois paliers, palier 1 d'abord.**

## Glossaire

- **Dolby Vision (DV)** : format HDR dont les métadonnées guident l'affichage image par image.
- **RPU** : le bloc de métadonnées Dolby Vision joint à chaque image du flux vidéo.
- **L5, ou zone utile** : champ de la RPU qui indique au téléviseur ou au projecteur où sont les bandes noires (en pixels, en haut, en bas, à gauche, à droite). Le projecteur assombrit ce que L5 désigne comme bande.
- **Profil 8.1** : Dolby Vision en une seule couche, compatible HDR10. C'est le cas des WEB-DL traités ici.
- **Recadré** : fichier dont les bandes noires ont été retirées de l'image (par exemple 3840×1600), donc dont le rapport largeur/hauteur n'est pas du 16:9.
- **framemd5** : liste de l'empreinte et de l'horodatage de chaque paquet de chaque piste. Deux listes identiques prouvent que le contenu et la synchronisation n'ont pas changé.

## 1. But

Supprimer la **bande d'image grisée** que le vidéoprojecteur (Google TV, appli Plex intégrée) affiche en haut et en bas de certains films en Dolby Vision.

- **Cause, prouvée le 06/12/2026.** Le même fichier montre la bande quand le projecteur est en Dolby Vision, et ne la montre plus en HDR10. Ces WEB-DL en profil 8.1 ont un L5 qui ne correspond pas à l'image.
- **Correction, prouvée le 06/12/2026 par la sonde 0.0.1.** L5 remis à zéro, RPU réinjectée sans réencodage, puis remultiplexage. Sur le *film recadré témoin* (3840×1600, L5 jusqu'à 37 px alors qu'il n'y a aucune bande), la bande a disparu sur le projecteur, avec Dolby Vision et HDR10+ conservés.
- **Second cas, en cours de vérification.** Le *film à format variable témoin* (3840×2160, format variable 2,39/IMAX) a un L5 fixe et asymétrique, `0/276`, alors que les bandes réelles alternent entre 276/276 et 0/0.

Hors périmètre : séries, conversion de profil 7 vers 8, profils 5 et 10, retrait du HDR10+, Home Assistant. Le choix du format Radarr est un chantier à part (voir § 8).

## 2. Les trois paliers (choix de la porte 2)

| Palier | Contenu | Condition pour passer au suivant |
|---|---|---|
| **1 — Lecture seule** (cette version) | Parcours du stock, analyse DV, rapport, écran Salle. `FILMS_ROOT` monté en `:ro` : aucune écriture possible dans les films. | Liste réelle des films touchés. **Règle de sortie : si seule une poignée de films est touchée, on les corrige avec la sonde et on s'arrête là.** |
| **2 — Correction sur bouton** | Un film à la fois, lancé à la main depuis la Salle. Remplacement, original mis dans `#recycle`, contrôles complets, arrêt au premier échec. Les 10 premiers films sont vérifiés sur le projecteur. | 10 corrections sans incident. |
| **3 — Continu** | Webhook Radarr, file continue avec pause pendant une lecture Plex, actualisation Plex et Radarr, plafond par nuit. | — |

Pas de test de restauration depuis `#recycle` avant la première correction (choix du propriétaire à la porte 2).

## 3. Palier 1 — ce que fait la version 0.1.0

### Parcours
- Le parcours prend `FILMS_ROOT`, au premier démarrage puis une fois par jour, ou sur le bouton « Relancer le parcours ».
- Il prend les `.mkv`, et exclut les dossiers qui commencent par un point, `#recycle`, `@eaDir` et le motif ` - DV corrige`.
- Signature d'un fichier : chemin, taille et date de modification. Un fichier déjà analysé avec la même signature n'est pas relu.

### Analyse, en lecture seule, un film à la fois, priorité basse
1. **Sans lecture complète :** `mkvmerge -J` donne la piste vidéo (codec, dimensions) et la présence d'une configuration Dolby Vision (bloc `dvvC`/`dvcC` ou propriété équivalente). Pas de HEVC : `non pris en charge`. Pas de Dolby Vision : `sans DV`. Seuls les films HEVC Dolby Vision sont lus en entier.
2. **Lecture de la RPU :** `dovi_tool extract-rpu <film> -o rpu.bin`. Le fichier est lu en entier : environ 3 minutes pour 13 Go, mesuré par la sonde.
3. **Métadonnées :** seul le JSON de `dovi_tool export -d level5=…` est utilisé (pas le texte du résumé). On y lit les plages et leurs valeurs L5. Le profil et le nombre d'images viennent de `dovi_tool info -i rpu.bin -f 0` (JSON).
4. **Décision**, enregistrée avec ses raisons :
   - profil autre que 8.1 (8.2, 8.4) : `à vérifier` ;
   - profils 5, 7, 10 : `non pris en charge` ;
   - fichier **recadré** (rapport largeur/hauteur différent de 16:9 à 1 % près) avec un L5 non nul : `à corriger` ;
   - L5 **asymétrique** (haut ≠ bas, ou gauche ≠ droite) sur au moins une plage : `à corriger` ;
   - fichier plein cadre avec un L5 symétrique non nul : `à vérifier` (la mesure des bandes est retirée de la V1, choix du Conseil) ;
   - L5 entièrement nul : `DV correct`.
5. **Ce qui est gardé en base** : profil, dimensions, nombre d'images, plages L5 brutes (pour toute règle future sans relire le film), état, raisons, durée de l'analyse.

### Écrans (navigation du socle)
- **Salle :**
  - en haut, le compteur par état et l'estimation du travail du palier 2 (nombre de films `à corriger`, total en Go, durée estimée à 25 min pour 13 Go) ;
  - le film en cours d'analyse ;
  - la liste filtrable par état, avec titre, dimensions, plages L5 et raison.
- **À traiter :** `à corriger`, `à vérifier`, échecs d'analyse.
- **Connexion :** Dossier des films (lecture seule, voyant, nombre de fichiers vus).
- **Réglages :** version, versions de dovi_tool, mkvmerge et ffmpeg, mode « lecture seule » affiché, bouton « Relancer le parcours » (POST protégé par le cookie), déconnexion.

## 4. Architecture

- Socle : FastAPI + Svelte 5 + Tailwind 4, image `ghcr.io/baloodusudouest/projectionniste:latest`, suivie par Watchtower.
- Outils dans l'image, en **versions figées**, affichées dans Réglages : dovi_tool, mkvtoolnix, ffmpeg.
- Un seul travailleur en arrière-plan, priorité basse (`nice 19`, `ionice -c3` si le système du NAS le permet). Pause automatique pendant une lecture Plex au palier 3 seulement.
- Base SQLite dans `/data`. Au démarrage, une analyse interrompue est remise en file.
- Machine : le NAS de la maison (stack Portainer), port **8109** (réseau local), HTTPS privé **9109**.
- **Volumes du palier 1 :**
  - `${FILMS_ROOT}:${FILMS_ROOT}:ro` (même chemin que Plex) ;
  - `${DOCKER_ROOT}/projectionniste:/data`.
- **Variables du palier 1 :** aucune nouvelle. Réutilisées : `CARNET_PASSWORD`, `FILMS_ROOT`, `DOCKER_ROOT`, `PUID`, `PGID`, `TZ`.
- Couleur : rouge velours de rideau, à confirmer contre le tableau de `socle/docs/format.md`.

## 5. Sécurité

- Cookie commun `maison_session`, mot de passe commun.
- `/health` public : ok, version, et des nombres sans titre (analysés, à corriger, à vérifier).
- Aucune écriture dans les films : le montage `:ro` est garanti par le noyau, pas par le code.
- Dépôt public : aucun titre réel, chemin, adresse ni nom ; tests sur fichiers fabriqués (`dovi_tool generate`, x265).

## 6. Critères de fin du palier 1

1. Fichier recadré fabriqué avec L5 non nul : `à corriger`, raison « recadré ».
2. Fichier 16:9 avec L5 `0/276` : `à corriger`, raison « asymétrique ».
3. Fichier 16:9 avec L5 `276/276` : `à vérifier`.
4. Fichier avec L5 nul : `DV correct`. Fichier HEVC sans DV : `sans DV`. Fichier non HEVC : `non pris en charge`.
5. Exclusions respectées (`#recycle`, `@eaDir`, dossier caché, ` - DV corrige`).
6. Un fichier inchangé n'est pas relu au parcours suivant ; un fichier modifié l'est.
7. Arrêt en pleine analyse : au redémarrage, le film est remis en file.
8. Le conteneur n'a aucun moyen d'écrire dans `FILMS_ROOT` (montage `:ro` vérifié par un test d'écriture qui doit échouer).
9. Écrans PC et iPhone : aucune erreur de page, aucun débordement horizontal ; contrôles GitHub (Tests, Image Docker) verts.
10. **Vraie installation :** le *film recadré témoin* (original) et le *film à format variable témoin* (original) sortent `à corriger`.

## 7. Paliers 2 et 3 (à construire plus tard, garde-fous déjà arrêtés)

### Remplacement (palier 2)
- **Ordre des opérations :**
  - l'original est déplacé dans `<dossier partagé>/#recycle/<chemin relatif>` (corbeille activée obligatoire, sinon `à traiter`), puis la sortie prend sa place par `os.replace` dans le même dossier partagé ;
  - contrôle `st_dev` au préalable, jamais `shutil.move`, `fsync` du fichier et du dossier ;
  - fichiers temporaires en `.part`, purgés au démarrage.
- **Garde contre Radarr :** inode, taille et date relevés au départ et relus juste avant le remplacement. Le moindre écart annule le travail.
- **Correction :** à partir de la RPU déjà lue (`dovi_tool editor`, `active_area.crop`), puis réinjection, puis remultiplexage. On recopie la langue, le nom, les drapeaux, les dimensions d'affichage et les réglages de couleur et HDR du conteneur.
- **Contrôles, tous obligatoires :**
  - framemd5 identique sur toutes les pistes, hors NAL 62 ;
  - `mkvmerge -J` normalisé identique ;
  - export Dolby Vision identique en dehors de L5 ;
  - L5 relu à 0 ;
  - HDR10+ présent en sortie s'il l'était dans la source ;
  - un avertissement de mkvmerge (code 1) donne `à vérifier`.
- **Arrêt de la file au premier échec.** Seuil plancher de place libre vérifié avant chaque étape.
- Pas de `chmod`, même PUID que les films.

### Continu (palier 3)
- **Webhook Radarr** en authentification Basic. Chemins traduits par une liste de correspondances, avec normalisation NFC et chemin final obligatoirement sous `FILMS_ROOT`. On attend que le fichier soit stable (2 min) avant de l'analyser.
- **Charge et calendrier :**
  - pause pendant une lecture Plex ;
  - aucun travail entre 04:45 et 05:15 ;
  - plafond par nuit.
- **Plex :** actualisation partielle du dossier du film. **Radarr :** relecture du film. Il faut vérifier que la progression de lecture Plex survit au remplacement.

### À vérifier avant le palier 2
- Comment le seed se fait : qBittorrent est sur un autre NAS que les films, donc l'import par Radarr est sans doute une copie (pas de lien dur entre deux NAS). Il faut le vérifier dans les réglages de Radarr et de qBittorrent.
- Ce que fait Radarr quand la taille d'un fichier change sous lui.

## 8. Radarr (chantier à part, précisé par le propriétaire le 07/12/2026)

L'idée d'un format qui favorise les Remux est gardée, mais le bon format reste à choisir. Il faut d'abord comparer ce que le projecteur lit le mieux : un WEB-DL DV 8.1 corrigé, un Remux profil 7 ou un fichier HDR10+. On écrira ensuite des formats personnalisés Radarr fondés sur des filtres dans les noms de sortie (DV, HDR10+, Remux, WEB-DL…).

## 9. Leçons de la sonde (vraie installation, 06/12/2026)

- dovi_tool lit la RPU directement dans le `.mkv`. Il faut environ 25 min de travail complet pour 13 Go sur le NAS.
- Les mesures de `cropdetect` sont fausses dans les scènes très sombres : c'est la raison pour laquelle cette mesure est retirée de la V1.
- mkvmerge repose la configuration Dolby Vision (`dvvC`). Les réglages de couleur du conteneur doivent être recopiés à la main.

## Jamais essayé sur la vraie installation

L'appli entière. Seuls la sonde et le diagnostic l'ont été (06/12/2026).

## Écarts de construction du palier 1 (07/12/2026, version 0.1.0)

Décisions prises en codant, sans réécrire ce qui précède :

- **ffprobe remplace `mkvmerge -J` pour le pré-filtre** (§ 3, étape 1) : `mkvmerge -J` n'expose pas la configuration Dolby Vision, `ffprobe -show_streams` la donne (`DOVI configuration record` : profil, compatibilité, couche d'amélioration). mkvtoolnix reste dans l'image pour le palier 2 ; sa version est affichée.
- **Le nombre d'images vient d'abord des plages de l'export L5** (dernière borne + 1) ; `dovi_tool info -s` ne sert que si l'export n'en donne aucune (§ 3, étape 3).
- **Tout profil autre que 8 est « non pris en charge »**, pas seulement 5, 7 et 10 ; un profil 8 avec couche d'amélioration aussi. Profil 8 avec compatibilité autre que 1 (8.2, 8.4) : « à vérifier ».
- **États en base** : en attente, en cours, DV correct, à corriger, à vérifier, sans DV, non pris en charge, échec d'analyse.
- **Les échecs d'analyse ne sont pas relus au parcours quotidien** (un film illisible n'est pas relu en entier chaque nuit) ; le bouton « Relancer le parcours » les remet en file.
- **Un parcours qui trouve la racine illisible, ou vide alors que la liste contient des films** (volume non monté), ne retire rien. Un sous-dossier illisible empêche aussi les retraits de ce parcours.
- **Variables propres** : `PROJECTIONNISTE_DATA` (dossier de données) et `PROJECTIONNISTE_PORT` (port d'écoute), en plus de `FILMS_ROOT`. Le mot de passe est `MAISON_PASSWORD` (le palier 1 ne lit pas `CARNET_PASSWORD`). `PROJECTIONNISTE_LECTURE_SEULE` n'a pas d'effet au palier 1 : l'appli est toujours en lecture seule.
- **Pas de réglage d'usage au palier 1** : la sauvegarde nocturne de l'Anneau et « Restaurer » sont branchées, sur une liste de réglages vide.
- **Service de l'écran Connexion** : identifiant `dossier-films` (à inscrire dans la liste fermée des identifiants du coffre).
- **Copie nocturne de la base** à 02:35 (heure de Paris), heure réservée par le socle (`maison.HEURES_COPIE`, depuis la 0.8.0).
- **Estimation du palier 2** : 25 min pour 13 Go, avec des Go de 1024³ octets (comme la sonde).
- **Couleur** : rouge velours `#a11734` (`oklch(0.46 0.17 17)`), texte crème posé dessus ; le focus utilise une variante plus claire, le rouge sombre n'étant pas assez contrasté sur le fond.


---

# Avenant — version 0.2.0 (12/12/2026) : classement fiable et palier 2

Cadrage du 12/12/2026, après lecture du rapport réel de la 0.1.1 (3 413 films). Mode Évolution.

## A. Constats du rapport réel
- « Non pris en charge » mélangeait deux choses : environ 1 420 films sans Dolby Vision dans un autre codec que HEVC (H.264, VC-1, AV1, VP9, MPEG-2) et une quarantaine de vrais films DV hors périmètre (profil 7 avec couche d'amélioration, profil 5). Le codec était testé avant la présence de DV.
- Sur 15 « à corriger », 9 ne l'étaient qu'à cause d'un écart d'un pixel (276/277, 0/1, 1/1, 1 px sur les côtés) : invisible sur la toile.
- Sur 60 « à vérifier », 59 sont plein cadre avec une zone utile symétrique de format classique (42 px ≈ 1,85 ; 276 px ≈ 2,39) : probablement justes, sauf film à format variable avec zone utile fixe (cas du film témoin à format variable). Seule une mesure des bandes tranche.
- 5 échecs : outil bloqué 6 h (file arrêtée d'autant), piste de sous-titres DVD abîmée qui fait échouer ffprobe, « Invalid PPS index », fichier illisible, DV annoncé sans RPU.
- Règle de sortie du palier 1 : il reste une poignée de vrais cas. **Choix du propriétaire : palier 2 quand même** (il prépare le palier 3, Radarr en continu), dans une seule 0.2.0 avec le classement.

## B. Classement (0.2.0)
1. **Tolérance de 2 px** : une zone utile de 2 px ou moins compte pour nulle, et un écart de 2 px ou moins entre haut et bas (ou gauche et droite) n'est pas une asymétrie.
2. **Sans DV d'abord** : la présence de la configuration DV est lue avant le codec. Pas de DV = « Sans DV », quel que soit le codec. DV dans un autre codec que HEVC (profil 9, 10…) = « Non pris en charge ».
3. **DV annoncé sans RPU** = « Sans DV », raison écrite.
4. **ffprobe** : en cas d'échec, second essai par `mkvmerge -J` (codec et dimensions) ; un fichier HEVC lu ainsi passe à dovi_tool, qui dit s'il y a du DV.
5. **Délai de dovi_tool selon la taille** : 3 min par Go, 30 min au moins (au lieu de 6 h fixes).
6. **Fichier illisible ou mal formé** (ffprobe et mkvmerge échouent, ou « Invalid PPS index ») : échec avec la raison « Fichier illisible ou mal formé : à retélécharger ».
7. **Mesure des bandes** pour les films DV 8.1 que les règles donnent « à corriger » ou « à vérifier » : 20 instants répartis (5 % à 95 % de la durée) plus le milieu de chaque plage L5 (Ultron), `cropdetect` (arrondi 2 px, une mesure par image, médiane de 12 images) à chaque instant, à priorité basse. Mesures écartées : image de moins de la moitié de la hauteur ou de 90 % de la largeur (scènes sombres). À chaque instant, la zone utile en vigueur (plage L5 de l'image) est comparée aux bandes mesurées :
   - la zone utile dépasse la bande mesurée de plus de 16 px en haut ou en bas à au moins un instant : **à corriger** (raison : instant et écart) ;
   - sinon, avec au moins 5 mesures retenues : **DV correct** (raison : « bandes mesurées conformes à la zone utile ») ;
   - moins de 5 mesures retenues : l'état des règles reste, raison « mesure impossible ».
8. **Nouvelle analyse au changement de règles** : une version des règles est gardée dans la base. Quand elle change, sont remis en file : « à corriger », « à vérifier », « échec », « non pris en charge » d'un codec autre que HEVC.

## C. Palier 2 — correction sur bouton
- **Où** : bouton « Corriger… » sur la fiche d'un film « à corriger » (Salle et À traiter). Confirmation avec taille, durée estimée (45 min pour 13 Go : la sonde mesurait 25 min sans les contrôles) et place libre. Un film à la fois ; l'analyse est en pause pendant une correction.
- **Refus** (raison affichée) : lecture seule ; une correction en cours ; une correction précédente en échec non acquittée (« Réarmer les corrections » dans Réglages) ; Plex non réglé ou film en lecture dans Plex ; corbeille `#recycle` absente ou fermée en écriture (essai réel d'écriture, jamais créée par l'appli) ; place insuffisante sur le volume des films (2,2 × la taille + 10 Go, revérifiée avant les étapes lourdes). Le bouton n'accepte qu'une demande JSON venue de l'écran de l'appli (`Origin`, `Sec-Fetch-Site`) avec la signature du film.
- **Étapes** : relevé inode, taille, date → extraction de la piste vidéo et de ses horodatages (`mkvextract timestamps_v2`) dans le dossier de travail caché `<FILMS_ROOT>/.projectionniste/c-<n°>/` (même volume que les films) → RPU avec zone utile à zéro (`dovi_tool editor`, `{"active_area":{"crop":true}}` seule) → réinjection sans AUD (`inject-rpu --no-add-aud`) → remultiplexage avec les horodatages d'origine, toutes les autres pistes, chapitres et pièces jointes, et les réglages de langue, nom, drapeaux, durée par défaut, dimensions d'affichage, couleur et HDR du conteneur recopiés.
- **Contrôles, tous obligatoires** : code de mkvmerge 0 (1 = avertissement : le film passe « à vérifier », rien n'est remplacé) ; `mkvmerge -J` normalisé identique (pistes, codecs, langues, noms, drapeaux, dimensions, chapitres, pièces jointes ; uid, statistiques et données privées exclus ; durée à 50 ms près) ; `framemd5` identiques piste par piste (piste, pts, taille, empreinte ; NAL 35 et 62 retirées des deux côtés) ; RPU relue dans la sortie identique octet pour octet à la RPU corrigée ; zone utile relue à 0 ; résumé `dovi_tool info` identique hors L5 ; nombre de RPU = nombre d'images.
- **Remplacement** (arbitrage d'Ultron, 12/12/2026) : inode, taille et date relus (le moindre écart annule) ; lecture Plex revérifiée ; même volume (`st_dev`) ; mode et propriétaire de l'original recopiés sur la sortie (choix du propriétaire) ; **lien dur** de l'original dans `<FILMS_ROOT>/#recycle/<chemin relatif>` (`os.link`, suffixe daté si le nom existe déjà) ; intention notée en base ; puis `os.replace` de la sortie sur le chemin du film : **il n'y a jamais d'instant sans fichier au chemin du film** ; `fsync` du fichier et des dossiers ; date du lien dans la corbeille mise au jour de la correction (vidage par ancienneté, choix du propriétaire). Rien n'est jamais effacé : l'original reste dans la corbeille DSM, qui se vide selon ses réglages. Un lien symbolique, un fichier hors de `FILMS_ROOT`, dans un dossier caché ou dans la corbeille est refusé.
- **Reprise au démarrage** : une correction notée « remplacement » est constatée faite (le chemin porte l'inode de la sortie) ou annulée (le second lien de l'original dans la corbeille est retiré) ; le dossier de travail est purgé.
- **Après** : état « Corrigé » (date, durée), signature mise à jour (le parcours ne le reprend pas), actualisation partielle de Plex sur le dossier du film. Bouton « Vu au projecteur » sur un film corrigé ; compteur « n / 10 » dans la Salle (condition du palier 3).
- **Échec** à n'importe quelle étape : travail effacé (dossier de travail et `.part`), original jamais touché, état « échec de correction » avec la raison, corrections bloquées jusqu'au réarmement. `.part` et dossier de travail purgés au démarrage.
- **Journal des écritures** : une ligne par correction (date, film, résultat, chemin dans la corbeille), visible dans Réglages.

## D. Plex
- Nouvelles variables : `PROJECTIONNISTE_PLEX_URL` (adresse de Plex) et `PROJECTIONNISTE_PLEX_JETON` (X-Plex-Token, toujours en en-tête, jamais dans l'adresse). Jeton vide : les corrections sont refusées (on ne peut pas vérifier la lecture en cours).
- Lecture en cours : `/status/sessions`, chemin du fichier comparé. Actualisation : section dont un dossier contient le film, `refresh?path=<dossier du film>`.
- Tuile Connexion « Plex » (lit : sessions et bibliothèques ; écrit : actualisation d'un dossier).

## E. Écrans
- Salle : avec « Tous les états », les films à traiter d'abord (à corriger, échec de correction, à vérifier, échec), puis par titre. Nouvelle tuile « Corrigés » (avec n / 10 vus au projecteur).
- Fiche : bouton « Corriger », ou raison du refus ; « Vu au projecteur » sur un corrigé.
- Réglages : lecture seule (origine), « Réarmer les corrections », journal des corrections.

## F. Stack
- `FILMS_ROOT` monté **en écriture** (plus de `:ro`). `PROJECTIONNISTE_LECTURE_SEULE` vide dès le premier déploiement (choix du propriétaire) ; `MAISON_LECTURE_SEULE=oui` ou `PROJECTIONNISTE_LECTURE_SEULE=oui` coupent les corrections.

## G. Critères de fin de la 0.2.0
1. Règles : 276/277 et 0/1 → DV correct ; 282/4 recadré → à corriger ; H.264 sans DV → Sans DV ; AV1 DV → non pris en charge ; DV sans RPU → Sans DV.
2. Mesure : fichier fabriqué plein cadre à format variable avec zone utile fixe → à corriger ; letterbox conforme → DV correct ; image sombre écartée.
3. Changement de règles : les bons états repartent en file, les autres non.
4. Correction d'un vrai petit fichier DV fabriqué : zone utile à 0, framemd5 identiques, original dans `#recycle`, nouveau fichier à la place, état Corrigé, Plex (faux service) actualisé.
5. Chaque refus testé (lecture seule, Plex en lecture, sans corbeille, sans place, échec non acquitté) ; un fichier modifié pendant le travail annule le remplacement ; un contrôle rouge laisse l'original intact.
6. En lecture seule, aucune écriture sous `FILMS_ROOT` (test existant étendu).
7. Écrans PC et iPhone sans erreur ni débordement ; contrôles GitHub verts.

## Jamais essayé sur la vraie installation (0.2.0)
Le remplacement sur le NAS (corbeille DSM, `st_dev`, propriétaire), l'API Plex réelle, la durée de la mesure des bandes sur le J4125, la réaction de Radarr à un fichier remplacé.

---

# 0.3.0 — contrôle de la langue (évolution du 12/12/2026)

## 1. But
Écarter les films importés par Radarr qui n'ont qu'une piste audio québécoise, sans jamais supprimer un film dont c'est la version originale. Radarr accepte depuis le 12/12/2026 une sortie « MULTi » sans marque québécoise comme VFF (format « MULTi présumé VFF ») et « FRENCH » seul pour un film de langue originale française (format « VO française (FRENCH) ») : seul le fichier dit la vérité.

## 2. Écrans
À traiter › Langue : VFQ écartés, À regarder (signalés et échecs), VFQ dans le stock, Équipes à exclure (bouton). Connexion : Radarr, Bazarr.

## 3. Données et flux
Radarr → webhook `POST /externe/radarr` (Basic, mot de passe propre). Projectionniste → Radarr (API v3 : film, historique, `history/failed`, `moviefile`, `command`, `config`, `customformat`) et → Bazarr (`PATCH /api/movies/subtitles`). Chemins : `PROJECTIONNISTE_RADARR_RACINE` (vu par Radarr) correspond à `FILMS_ROOT`.

## 4. Règles
- Piste française : `fr-CA` ou titre VFQ/VQ/Québec/Québécois/Canadien/Canadian → québécoise ; `fr-XX` autre, titre VFF/VF2/VFi/TrueFrench/France, ou sans précision → VFF (choix du propriétaire : une piste « fre » sans titre est considérée VFF).
- VFQ seul et VO non française → écarté (si ni lecture seule, ni 3 écarts déjà, ni corbeille de Radarr désactivée, ni sortie introuvable). VO française → sous-titres français complets par Bazarr s'il n'y en a pas.
- Stock : signalé seulement. Équipes : proposées à 2 écarts, exclues sur bouton.

## 5. Sécurité
Mot de passe du webhook en temps constant, 16 caractères au moins, jamais dans l'adresse. Clés de Radarr et Bazarr en en-tête. Lecture seule : rien n'est écrit chez Radarr ni Bazarr. Le dossier des films n'est jamais écrit par ce contrôle (la suppression est faite par Radarr, dans sa corbeille).

## 6. Critères de fin
Règles couvertes (fr-FR, fr-CA, titres, sans précision, VFF + VFQ, sans français) ; webhook (fermé, faux mot de passe, jeton dans l'adresse refusé, Test ignoré) ; VFQ seul → appels Radarr attendus ; VFF → aucun ; VO française → Bazarr (avec film pas encore connu) ; lecture seule prouvée ; limite de 3 écarts ; équipe proposée à 2, bouton → format réécrit sans perdre ses conditions ; écrans PC et iPhone ; contrôles verts.

## Arbitrages d'Ultron (porte du 12/12/2026)
Retenus : alerte si Radarr cesse de suivre les films supprimés ou si sa corbeille est désactivée ; mise à niveau (l'ancien VFF est dans la corbeille de Radarr) ; fichier attendu 10 min ; copie du format avant écriture et relecture ; Bazarr réessayé jusqu'à 1 h ; évènement « Test » ; mot de passe propre au webhook (pas `MAISON_JETON`) ; 16 caractères au moins. Accepté : une piste « fre » sans titre passe pour du VFF.
Écart de construction : Projectionniste ne lie plus l'original dans `#recycle` lui-même : la corbeille de Radarr (`/Films/#recycle/`, 7 jours, relevée le 12/12/2026) s'en charge ; Radarr relance lui-même la recherche après un échec (« Redownload failed » actif).

## Jamais essayé sur la vraie installation (0.3.0)
Le webhook réel de Radarr, l'API réelle de Bazarr, la correspondance des chemins QNAP / Synology, les vraies étiquettes de pistes des sorties françaises, la durée de lecture du stock sur le NAS.


---

# H. File de corrections et correction automatique (0.5.0, 13/12/2026)

Demande du propriétaire (13/12/2026) : « correction automatique dès qu'il y a un élément trouvé, ou au moins permettre de rajouter les corrections à la suite (sans attendre que la précédente soit finie) ». Choix faits en questions cliquables.

## 1. File + automatique en option
- **File** : on ajoute des films à corriger à la suite pendant qu'une correction tourne ; ils passent **un par un, dans l'ordre**. Le bouton « Corriger… » d'un film passe toujours par la file : si rien ne tourne, le travailleur le prend aussitôt (« Correction lancée ») ; sinon il prend sa place (« En file, position n »). Un film n'est qu'une fois dans la file.
- **Correction automatique** : réglage d'usage `corriger_auto` (« Corriger automatiquement les films trouvés »), **éteint par défaut**, dans Réglages, sauvegardé chaque nuit par l'Anneau comme les autres réglages (aucune variable de stack). Allumé, chaque film qui devient « à corriger » **à la fin de son analyse** entre dans la file (origine « auto »). Les films qui arrivent par Radarr y entrent de la même façon, une fois vus par le parcours et analysés.
- **« Tout ajouter à la file »** (Salle, À traiter, et Réglages quand l'automatique est allumé) : chaque film « à corriger » pas encore dans la file, dans l'ordre de la liste. Les échecs de correction n'y vont pas (ils ne sont pas « à corriger »). Utile aussi sans l'automatique.
- **Retirer** un film de la file : bouton dans la Salle (file) et sur la fiche du film. Pas de monter / descendre.

## 2. Échecs, refus et pauses
- **Échec d'une correction de la file** : le film est sauté ; il reste « échec de correction » avec sa raison ; la file continue avec les suivants. **Plus de blocage global** jusqu'au réarmement pour un échec propre à un film (l'ancien blocage n'est plus posé ; s'il reste en base d'une version précédente, il est respecté et « Réarmer » l'enlève).
- **Refus généraux** (lecture seule, `FILMS_ROOT` absent, corbeille `#recycle` absente ou fermée, Plex non réglé ou muet) : la file est **en pause** avec la raison affichée (« File en pause : … »), rien n'en est retiré ; elle reprend seule quand la cause disparaît (revérifiée à chaque tour du travailleur, toutes les minutes, ou dès un geste). Le bouton de l'écran, lui, refuse tout de suite avec la raison (comme avant).
- **Place insuffisante pour CE film** : il sort de la file avec la raison (« place insuffisante »), il reste « à corriger » ; la raison est écrite en tête des raisons du film.
- **Lecture Plex** du film suivant : la file attend la fin de la lecture, sans retirer le film (l'analyse continue pendant la pause). Si la lecture commence pendant la correction (contrôle juste avant le remplacement), rien n'est remplacé, le film n'est pas mis en échec : il reprend sa place en tête de la file, qui attend.
- **Signature** : un film dont la signature (taille-date) a changé depuis son ajout est retiré de la file avec la raison « le film a changé », jamais corrigé. Un film qui n'est plus dans la liste, ou plus « à corriger », est retiré aussi.
- Aucune autre limite : pas d'horaires, pas de plafond.

## 3. Ce qui ne change pas
Tout le palier 2 (§ C) reste identique pour chaque correction : relevés inode/taille/date, contrôles obligatoires, lien dur dans `#recycle`, `os.replace`, reprise au démarrage. Un seul travail lourd à la fois (`verrou_lourd`) : l'analyse est en pause pendant une correction **et tant que la file avance** (elle reprend pendant une pause de la file). Le bouton n'accepte qu'une demande JSON de l'écran (`_meme_origine`) avec la signature du film ; « Retirer » et « Tout ajouter » aussi. Le compteur « n / 10 vus au projecteur » reste dans la Salle.

## 4. Construction
- Base : table `file_corrections` (film_id unique, ordre, ajouté le, origine `main`|`auto`, signature), créée par `CREATE TABLE IF NOT EXISTS` (migration douce).
- `Atelier` (`app/correction.py`) : un travailleur de fond (tâche asyncio, lancé au premier ajout, et au démarrage si la file n'est pas vide) prend le premier film quand rien n'est en cours ; `prochain()` fait les vérifications sans écrire ; chaque correction passe par `executer` → `corriger` comme avant. Après chaque film fini, sauté ou retiré : `A_TRAITER.oublier()` (tâche de fond, hors middleware) et réveil de l'analyse.
- API : `POST /api/films/{id}/corriger` (ajoute à la file ; rend `en_file`, `position`, `message`), `POST /api/file/tout`, `POST /api/file/{id}/retirer` ; `/api/resume` → `corrections.file` (films dans l'ordre : titre, origine, position ; pause ; auto ; nombre hors file ; derniers sortis) ; `/api/films` → `occupe` et `file_position` de chaque film.
- « À traiter » (contrat 4) : mêmes tuiles ; un film en file reste compté une fois, dans « À corriger ».
- Écrans : Salle (file sous la correction en cours, « auto », « Retirer », bandeau de pause, « Tout ajouter à la file »), fiche (« Ajouter à la file » quand une correction tourne ou que la file n'est pas vide ; position et « Retirer » pour un film en file), Réglages (interrupteur et « Enregistrer » ; le bloc « Restaurer les réglages » apparaît avec ce premier réglage d'usage).

## Jamais essayé sur la vraie installation (0.5.0)
Tout : la file sur le NAS, la reprise après une pause réelle (corbeille DSM, Plex), l'enchaînement de plusieurs corrections longues, la correction automatique sur les films trouvés par le parcours.
