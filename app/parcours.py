"""Parcours du dossier des films (FILMS_ROOT) : la liste des .mkv et leur signature (chemin, taille, date de modification).

Lecture seule : on ne fait que lister (scandir et stat). Rien n'est ouvert, rien n'est écrit sous FILMS_ROOT.
"""
from __future__ import annotations

import os
from pathlib import Path

from .base import Base

DOSSIERS_EXCLUS = {"#recycle", "@eaDir"}      # corbeille et vignettes du NAS
MOTIF_COPIE_CORRIGEE = " - DV corrige"        # copie corrigée de la sonde 0.0.1 : jamais ré-analysée
EXTENSION = ".mkv"


class ErreurParcours(Exception):
    """Le parcours n'a pas pu se faire (dossier illisible…) : le message est montré tel quel."""


def dossier_exclu(nom: str) -> bool:
    return nom.startswith(".") or nom in DOSSIERS_EXCLUS


def fichier_retenu(nom: str) -> bool:
    return (nom.lower().endswith(EXTENSION) and not nom.startswith(".")
            and MOTIF_COPIE_CORRIGEE not in nom)


def titre_de(chemin: Path, racine: Path) -> str:
    """Titre déduit du nom du dossier du film ; un film posé directement à la racine prend le nom de son fichier."""
    return chemin.parent.name if chemin.parent != racine else chemin.stem


def lister(racine: Path) -> tuple[dict[str, tuple[int, int, str]], int]:
    """Les .mkv sous la racine : chemin -> (taille, mtime_ns, titre). Rend aussi le nombre de dossiers illisibles
    (un parcours incomplet n'a pas le droit de faire disparaître des films de la liste)."""
    erreurs = 0

    def _erreur(_exc: OSError) -> None:
        nonlocal erreurs
        erreurs += 1

    vus: dict[str, tuple[int, int, str]] = {}
    for dossier, sous_dossiers, fichiers in os.walk(racine, onerror=_erreur, followlinks=False):
        sous_dossiers[:] = sorted(d for d in sous_dossiers if not dossier_exclu(d))
        for nom in sorted(fichiers):
            if not fichier_retenu(nom):
                continue
            chemin = Path(dossier) / nom
            try:
                st = chemin.stat()
            except OSError:
                erreurs += 1
                continue
            if not chemin.is_file():
                continue
            vus[str(chemin)] = (st.st_size, st.st_mtime_ns, titre_de(chemin, racine))
    return vus, erreurs


def parcourir(base: Base, racine: Path | None, relancer_echecs: bool = False) -> dict:
    """Un parcours complet : met la base en accord avec le dossier. Rend les compteurs
    {vus, nouveaux, modifies, retires, relances, incomplet}."""
    if racine is None:
        raise ErreurParcours("FILMS_ROOT n'est pas réglé dans la stack.")
    if not racine.is_dir() or not os.access(racine, os.R_OK | os.X_OK):
        raise ErreurParcours("Le dossier des films n'est pas lisible : parcours ignoré, la liste reste telle quelle.")
    vus, erreurs = lister(racine)
    if not vus and base.compteurs_total():
        # un dossier vide alors qu'on connaît des films : volume non monté plutôt que vidé. On n'efface rien.
        raise ErreurParcours("Aucun film trouvé alors que la liste en contient : volume non monté ? "
                             "Parcours ignoré, la liste reste telle quelle.")
    compte = base.synchroniser(vus, relancer_echecs=relancer_echecs, retirer=erreurs == 0)
    compte["incomplet"] = erreurs > 0
    return compte
