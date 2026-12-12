"""Réglages lus dans l'environnement du conteneur. Aucune valeur personnelle dans le code.

Variables de la stack : MAISON_PASSWORD (commun), FILMS_ROOT (racine du parcours), PROJECTIONNISTE_DATA (dossier de
données), PROJECTIONNISTE_PORT (port d'écoute du conteneur), PROJECTIONNISTE_PLEX_URL et PROJECTIONNISTE_PLEX_JETON
(Plex : lecture en cours et actualisation après une correction). Les variables communes (MAISON_JETON, ANNEAU_CLE,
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
    )
