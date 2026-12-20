"""Réglages lus dans l'environnement du conteneur. Aucune valeur personnelle dans le code.

Variables de la stack : MAISON_PASSWORD (commun), FILMS_ROOT (racine du parcours), PROJECTIONNISTE_DATA (dossier de
données), PROJECTIONNISTE_PORT (port d'écoute du conteneur), PROJECTIONNISTE_PLEX_URL et PROJECTIONNISTE_PLEX_JETON
(Plex : lecture en cours et actualisation après une correction).
0.3.0 (contrôle de la langue) : PROJECTIONNISTE_RADARR_URL, PROJECTIONNISTE_RADARR_JETON (clé d'API de Radarr),
PROJECTIONNISTE_RADARR_RACINE (dossier des films vu par Radarr, ex. /Films, qui correspond à FILMS_ROOT),
PROJECTIONNISTE_RADARR_WEBHOOK_JETON (mot de passe du webhook « Connect » de Radarr ; vide : porte fermée),
PROJECTIONNISTE_BAZARR_URL et PROJECTIONNISTE_BAZARR_JETON (sous-titres des films de VO française en VFQ). Les variables communes (MAISON_JETON, ANNEAU_CLE,
MAISON_LECTURE_SEULE…) sont lues par maison.py.

Palier 2 (0.2.0) : les corrections écrivent dans FILMS_ROOT. Elles sont coupées par la lecture seule
(`PROJECTIONNISTE_LECTURE_SEULE=oui`, ou `MAISON_LECTURE_SEULE=oui` sans forçage propre) ou par un montage `:ro`.
L'analyse, elle, n'écrit jamais dans les films.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import maison

APPLI = "projectionniste"
VARIABLE_LECTURE_SEULE = "PROJECTIONNISTE_LECTURE_SEULE"


@dataclass(frozen=True)
class Config:
    password: str
    data: Path
    static: Path
    attente_connexion: bool = True       # délai anti-essais ; coupé dans les tests
    lecture_seule: bool = True           # vrai : aucune correction (les films ne sont jamais écrits)
    origine_lecture_seule: str = "réglage par défaut"
    films_root: Path | None = None       # FILMS_ROOT : racine du parcours et du dossier partagé (corbeille #recycle)
    taches_de_fond: bool = True          # parcours quotidien et analyse ; coupées dans les tests qui n'en veulent pas
    plex_url: str = ""                   # PROJECTIONNISTE_PLEX_URL, ex. http://<NAS>:32400
    plex_jeton: str = ""                 # PROJECTIONNISTE_PLEX_JETON (X-Plex-Token) ; vide : corrections refusées
    radarr_url: str = ""                 # PROJECTIONNISTE_RADARR_URL, ex. http://<QNAP>:7878
    radarr_jeton: str = ""               # PROJECTIONNISTE_RADARR_JETON (X-Api-Key)
    radarr_racine: str = ""              # PROJECTIONNISTE_RADARR_RACINE : dossier des films vu par Radarr (ex. /Films)
    webhook_jeton: str = ""              # PROJECTIONNISTE_RADARR_WEBHOOK_JETON ; vide : webhook fermé
    bazarr_url: str = ""                 # PROJECTIONNISTE_BAZARR_URL, ex. http://<QNAP>:6767
    bazarr_jeton: str = ""               # PROJECTIONNISTE_BAZARR_JETON (X-API-KEY)
    changelog: Path | None = None        # 0.7.0 : CHANGELOG.md lu par /api/changelog ; None = celui de l'image (main.CHANGELOG)


def charger() -> Config:
    mot_de_passe = maison.mot_de_passe()
    if len(mot_de_passe) < 12:
        raise SystemExit("MAISON_PASSWORD est absent ou trop court (12 caractères au moins) : "
                         "Projectionniste ne démarre pas.")
    racine = os.environ.get("FILMS_ROOT", "").strip()
    return Config(
        password=mot_de_passe,
        data=Path(os.environ.get("PROJECTIONNISTE_DATA", "/data")),
        static=Path(__file__).parent / "static",
        lecture_seule=maison.lecture_seule(VARIABLE_LECTURE_SEULE),
        origine_lecture_seule=maison.origine_lecture_seule(VARIABLE_LECTURE_SEULE),
        films_root=Path(racine) if racine else None,
        plex_url=os.environ.get("PROJECTIONNISTE_PLEX_URL", "").strip().rstrip("/"),
        plex_jeton=os.environ.get("PROJECTIONNISTE_PLEX_JETON", "").strip(),
        radarr_url=os.environ.get("PROJECTIONNISTE_RADARR_URL", "").strip().rstrip("/"),
        radarr_jeton=os.environ.get("PROJECTIONNISTE_RADARR_JETON", "").strip(),
        radarr_racine=os.environ.get("PROJECTIONNISTE_RADARR_RACINE", "").strip().rstrip("/"),
        webhook_jeton=os.environ.get("PROJECTIONNISTE_RADARR_WEBHOOK_JETON", "").strip(),
        bazarr_url=os.environ.get("PROJECTIONNISTE_BAZARR_URL", "").strip().rstrip("/"),
        bazarr_jeton=os.environ.get("PROJECTIONNISTE_BAZARR_JETON", "").strip(),
    )
