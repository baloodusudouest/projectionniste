"""Réglages lus dans l'environnement du conteneur. Aucune valeur personnelle dans le code.

Variables de la stack : MAISON_PASSWORD (commun), FILMS_ROOT (racine du parcours, montée en lecture seule),
PROJECTIONNISTE_DATA (dossier de données), PROJECTIONNISTE_PORT (port d'écoute du conteneur).
Les variables communes (MAISON_JETON, ANNEAU_CLE…) sont lues par maison.py.

Palier 1 (0.1.0) : l'appli est TOUJOURS en lecture seule. Aucun code de ce palier n'écrit dans FILMS_ROOT ; le montage
`:ro` du conteneur le garantit en plus. PROJECTIONNISTE_LECTURE_SEULE n'a donc pas d'effet avant le palier 2
(où `maison.lecture_seule("PROJECTIONNISTE_LECTURE_SEULE")` prendra le relais pour les écritures dans les films).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import maison

APPLI = "projectionniste"
ORIGINE_PALIER_1 = "palier 1"


@dataclass(frozen=True)
class Config:
    password: str
    data: Path
    static: Path
    attente_connexion: bool = True       # délai anti-essais ; coupé dans les tests
    lecture_seule: bool = True           # palier 1 : toujours vrai
    origine_lecture_seule: str = ORIGINE_PALIER_1
    films_root: Path | None = None       # FILMS_ROOT : racine du parcours (montée en lecture seule)
    taches_de_fond: bool = True          # parcours quotidien et analyse ; coupées dans les tests qui n'en veulent pas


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
        lecture_seule=True,
        origine_lecture_seule=ORIGINE_PALIER_1,
        films_root=Path(racine) if racine else None,
    )
