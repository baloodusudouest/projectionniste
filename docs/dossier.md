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
- **Copie nocturne de la base** à 02:30 (heure de Paris), `maison.HEURES_COPIE` ne connaissant pas encore Projectionniste.
- **Estimation du palier 2** : 25 min pour 13 Go, avec des Go de 1024³ octets (comme la sonde).
- **Couleur** : rouge velours `#a11734` (`oklch(0.46 0.17 17)`), texte crème posé dessus ; le focus utilise une variante plus claire, le rouge sombre n'étant pas assez contrasté sur le fond.

