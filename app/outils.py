"""Les trois outils en ligne de commande de Projectionniste : ffprobe, dovi_tool, mkvmerge (versions seulement au palier 1).

Tout passe par `lancer` : priorité basse (os.nice(19) dans le sous-processus, ionice -c3 s'il est utilisable), délai
maximal, message d'erreur sans chemin ni secret. Aucune fonction d'ici n'écrit hors du dossier de travail qu'on lui donne :
le film n'est ouvert qu'en lecture par les outils.
"""
from __future__ import annotations

import functools
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .regles import compter_images

DELAI_SONDE_S = 300            # ffprobe ne lit que l'en-tête du fichier
DELAI_OUTIL_S = 6 * 3600       # dovi_tool lit le film en entier : plusieurs minutes, bien plus sous priorité basse
DELAI_VERSION_S = 15

# Lancé à la place de la commande : abaisse la priorité du processus (os.nice dans le sous-processus, sans preexec_fn,
# peu sûr quand l'appli a plusieurs fils), puis remplace le processus par la vraie commande.
_AMORCE = ("import os, sys\n"
           "try:\n    os.nice(19)\nexcept OSError:\n    pass\n"
           "try:\n    os.execvp(sys.argv[1], sys.argv[1:])\nexcept OSError:\n    sys.exit(127)\n")

CODE_INTROUVABLE = 127         # rendu par l'amorce quand la commande n'existe pas
DOVI_DANS_FFPROBE = "DOVI configuration record"


class ErreurOutil(Exception):
    """Un outil a échoué : le message est destiné à l'écran (déjà court, sans chemin)."""


@functools.lru_cache(maxsize=1)
def ionice_utilisable() -> bool:
    """ionice -c3 (idle) existe et le système l'accepte ; sinon on s'en passe, sans échouer (DSM peut le refuser)."""
    exe = shutil.which("ionice")
    if not exe:
        return False
    try:
        r = subprocess.run([exe, "-c3", "true"], capture_output=True, timeout=DELAI_VERSION_S)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def commande_basse_priorite(commande: list[str]) -> list[str]:
    """La commande précédée de ce qui abaisse sa priorité processeur (toujours) et disque (si possible)."""
    prefixe = ["ionice", "-c3"] if ionice_utilisable() else []
    return prefixe + [sys.executable, "-I", "-c", _AMORCE, *commande]


def _nettoyer(texte: str, masques: dict[str, str]) -> str:
    for brut, mot in masques.items():
        texte = texte.replace(brut, mot)
    return texte


def lancer(commande: list[str], *, cwd: Path | None = None, delai: float = DELAI_OUTIL_S, masques: dict[str, str] | None = None,
           priorite_basse: bool = True) -> str:
    """Lance l'outil, rend sa sortie standard. Échec ou délai dépassé : ErreurOutil (message court, sans chemin)."""
    masques = masques or {}
    nom = Path(commande[0]).name
    final = commande_basse_priorite(commande) if priorite_basse else commande
    try:
        r = subprocess.run(final, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=delai, stdin=subprocess.DEVNULL)
    except FileNotFoundError as exc:
        raise ErreurOutil(f"{nom} est introuvable dans l'image.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ErreurOutil(f"{nom} n'a pas fini en {int(delai // 60)} min : arrêté.") from exc
    except OSError as exc:
        raise ErreurOutil(f"{nom} n'a pas pu démarrer ({exc.__class__.__name__}).") from exc
    if r.returncode == CODE_INTROUVABLE:
        raise ErreurOutil(f"{nom} est introuvable dans l'image.")
    if r.returncode != 0:
        lignes = [ligne.strip() for ligne in (r.stderr or r.stdout or "").splitlines() if ligne.strip()]
        fin = _nettoyer(lignes[-1], masques) if lignes else "aucun message"
        raise ErreurOutil(f"{nom} a échoué (code {r.returncode}) : {fin}")
    return r.stdout


# ---------------------------------------------------------------- versions

def _premiere_ligne(commande: list[str]) -> str | None:
    try:
        r = subprocess.run(commande, capture_output=True, text=True, errors="replace", timeout=DELAI_VERSION_S, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    sortie = (r.stdout or r.stderr or "").strip().splitlines()
    return sortie[0].strip() if r.returncode == 0 and sortie else None


def _extraire(motif: str, ligne: str | None) -> str | None:
    m = re.search(motif, ligne or "")
    return m.group(1) if m else None


def versions() -> dict[str, str | None]:
    """Versions des outils, lues au démarrage : {« dovi_tool »: « 2.3.4 », « mkvmerge »: « v82.0 », « ffprobe »: « 6.1.1 »}.
    None si l'outil est absent ou ne répond pas."""
    return {
        "dovi_tool": _extraire(r"(\d+(?:\.\d+)+)", _premiere_ligne(["dovi_tool", "--version"])),
        "mkvmerge": _extraire(r"(v\d+(?:\.\d+)*)", _premiere_ligne(["mkvmerge", "--version"])),
        "ffprobe": _extraire(r"version\s+(\S+)", _premiere_ligne(["ffprobe", "-version"])),
    }


# ---------------------------------------------------------------- lecture d'un film

def sonder_video(film: Path) -> dict:
    """Pré-filtre sans lecture complète : `ffprobe -show_streams` sur la première piste vidéo.
    Rend {codec, largeur, hauteur, dv}, dv = None (pas de Dolby Vision) ou {profil, compat, el}."""
    sortie = lancer(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_streams", "-of", "json", str(film)],
                    delai=DELAI_SONDE_S, masques={str(film): "le film"})
    try:
        flux = (json.loads(sortie).get("streams") or [None])[0]
    except ValueError as exc:
        raise ErreurOutil("ffprobe a rendu une réponse illisible.") from exc
    if not flux:
        raise ErreurOutil("Aucune piste vidéo dans le fichier.")
    dv = None
    for donnee in flux.get("side_data_list") or []:
        if isinstance(donnee, dict) and donnee.get("side_data_type") == DOVI_DANS_FFPROBE:
            dv = {"profil": _entier_ou_none(donnee.get("dv_profile")),
                  "compat": _entier_ou_none(donnee.get("dv_bl_signal_compatibility_id")),
                  "el": bool(donnee.get("el_present_flag"))}
            break
    return {"codec": str(flux.get("codec_name") or ""), "largeur": int(flux.get("width") or 0),
            "hauteur": int(flux.get("height") or 0), "dv": dv}


def _entier_ou_none(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def extraire_l5(film: Path, travail: Path) -> tuple[dict, int | None]:
    """Lit la RPU du film (lecture complète) et exporte ses zones utiles L5. Les fichiers temporaires restent dans
    `travail` (jamais à côté du film) ; l'appelant le supprime. Rend (JSON de l'export, nombre d'images)."""
    masques = {str(film): "le film", str(travail): "le dossier de travail"}
    rpu, l5 = travail / "rpu.bin", travail / "l5.json"
    lancer(["dovi_tool", "extract-rpu", str(film), "-o", str(rpu)], cwd=travail, masques=masques)
    if not rpu.is_file() or rpu.stat().st_size == 0:
        raise ErreurOutil("dovi_tool n'a trouvé aucune RPU dans le film.")
    lancer(["dovi_tool", "export", "-i", str(rpu), "-d", f"level5={l5}"], cwd=travail, masques=masques)
    try:
        export = json.loads(l5.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ErreurOutil("dovi_tool n'a pas écrit l'export des zones utiles (L5).") from exc
    if not isinstance(export, dict):
        raise ErreurOutil("Export des zones utiles (L5) illisible.")
    images = compter_images(export)
    if images is None:                       # aucun JSON ne donne le nombre d'images : le résumé de dovi_tool
        resume = lancer(["dovi_tool", "info", "-i", str(rpu), "-s"], cwd=travail, masques=masques)
        m = re.search(r"Frames:\s*(\d+)", resume)
        images = int(m.group(1)) if m else None
    return export, images
