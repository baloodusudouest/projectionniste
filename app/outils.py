"""Les outils en ligne de commande de Projectionniste : ffprobe, ffmpeg (mesure des bandes), dovi_tool, mkvmerge.

Tout passe par `lancer` : priorité basse (os.nice(19) dans le sous-processus, ionice -c3 s'il est utilisable), délai
maximal, message d'erreur sans chemin ni secret. Aucune fonction d'ici n'écrit hors du dossier de travail qu'on lui donne :
le film n'est ouvert qu'en lecture par les outils.
"""
from __future__ import annotations

import functools
import json
import re
import statistics
import shutil
import subprocess
import sys
from pathlib import Path

from .regles import compter_images, lire_plages

DELAI_SONDE_S = 300            # ffprobe ne lit que l'en-tête du fichier
DELAI_OUTIL_S = 6 * 3600       # plafond absolu d'un outil
DELAI_MINIMUM_S = 30 * 60      # dovi_tool : 30 min au moins…
DELAI_PAR_GO_S = 3 * 60        # … et 3 min par Go (avenant § B.5 ; un film de 8 Go a bloqué 6 h en 0.1.x)
DELAI_PLUS_DE_TEMPS_S = 18 * 3600   # 0.7.0 : plafond du geste « Relancer avec plus de temps » (délai × 3)
DELAI_MESURE_S = 300           # une mesure de bandes : quelques secondes d'images décodées
DELAI_VERSION_S = 15
OCTETS_PAR_GO = 1024 ** 3

# Mesure des bandes (avenant § B.7) : 20 instants de 5 % à 95 % de la durée, 12 images analysées à chacun
INSTANTS_MESURE = 20
IMAGES_MESURE = 12
FILTRE_MESURE = "cropdetect=limit=0.1:round=2:reset=1:skip=0"

# Messages qui disent qu'un fichier est abîmé ou mal formé (avenant § B.6)
MOTIFS_FICHIER_ABIME = ("Invalid PPS index", "Invalid data found when processing input", "EBML header parsing failed",
                        "End of file", "moov atom not found", "could not find codec parameters")
FICHIER_ILLISIBLE = "Fichier illisible ou mal formé : à retélécharger."

# Lancé à la place de la commande : abaisse la priorité du processus (os.nice dans le sous-processus, sans preexec_fn,
# peu sûr quand l'appli a plusieurs fils), puis remplace le processus par la vraie commande.
_AMORCE = ("import os, sys\n"
           "try:\n    os.nice(19)\nexcept OSError:\n    pass\n"
           "try:\n    os.execvp(sys.argv[1], sys.argv[1:])\nexcept OSError:\n    sys.exit(127)\n")

CODE_INTROUVABLE = 127         # rendu par l'amorce quand la commande n'existe pas
DOVI_DANS_FFPROBE = "DOVI configuration record"


class ErreurOutil(Exception):
    """Un outil a échoué : le message est destiné à l'écran (déjà court, sans chemin)."""


class FichierIllisible(ErreurOutil):
    """Le fichier lui-même est abîmé ou mal formé (pas l'outil) : à retélécharger."""


class PasDeRpu(ErreurOutil):
    """Le fichier annonce du Dolby Vision mais ne contient aucune RPU."""


def delai_selon_taille(octets: int, facteur: int = 1) -> float:
    """Délai d'un outil qui lit tout le film : 3 min par Go, 30 min au moins, 6 h au plus. 0.7.0 : `facteur` > 1
    (« Relancer avec plus de temps », facteur 3) multiplie ce délai, au plus 18 h."""
    base = float(min(DELAI_OUTIL_S, max(DELAI_MINIMUM_S, DELAI_PAR_GO_S * octets / OCTETS_PAR_GO)))
    if facteur <= 1:
        return base
    return float(min(DELAI_PLUS_DE_TEMPS_S, base * facteur))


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
           priorite_basse: bool = True, sortie_erreur: bool = False, codes_ok: tuple[int, ...] = (0,)) -> str:
    """Lance l'outil, rend sa sortie standard (ou d'erreur : ffmpeg y écrit ses mesures). Échec ou délai dépassé :
    ErreurOutil (message court, sans chemin) ; FichierIllisible si le message dit que le fichier est abîmé."""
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
    if r.returncode not in codes_ok:
        texte = r.stderr or r.stdout or ""
        lignes = [ligne.strip() for ligne in texte.splitlines() if ligne.strip()]
        fin = _nettoyer(lignes[-1], masques) if lignes else "aucun message"
        if any(motif in texte for motif in MOTIFS_FICHIER_ABIME):
            raise FichierIllisible(f"{FICHIER_ILLISIBLE} ({nom} : {fin})")
        raise ErreurOutil(f"{nom} a échoué (code {r.returncode}) : {fin}")
    return r.stderr if sortie_erreur else r.stdout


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
    """Pré-filtre sans lecture complète : `ffprobe -show_streams -show_format` sur la première piste vidéo.
    Rend {codec, largeur, hauteur, dv, ips, duree_s, source}, dv = None (pas de Dolby Vision) ou {profil, compat, el}.
    Si ffprobe échoue (ex. piste de sous-titres DVD abîmée), second essai par `mkvmerge -J` : codec et dimensions,
    dv = « inconnu » (source « mkvmerge »), à confirmer par dovi_tool. Les deux échouent : FichierIllisible."""
    masques = {str(film): "le film"}
    try:
        sortie = lancer(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_streams", "-show_format", "-of", "json",
                         str(film)], delai=DELAI_SONDE_S, masques=masques)
        donnees = json.loads(sortie)
    except (ErreurOutil, ValueError) as exc:
        if isinstance(exc, ErreurOutil) and "introuvable" in str(exc):
            raise                                   # outil absent de l'image : ce n'est pas le fichier
        try:
            return _sonder_par_mkvmerge(film)
        except ErreurOutil as exc2:
            if "introuvable" in str(exc2):
                raise exc from exc2
            raise FichierIllisible(FICHIER_ILLISIBLE) from exc
    flux = (donnees.get("streams") or [None])[0]
    if not flux:
        raise ErreurOutil("Aucune piste vidéo dans le fichier.")
    dv = None
    for donnee in flux.get("side_data_list") or []:
        if isinstance(donnee, dict) and donnee.get("side_data_type") == DOVI_DANS_FFPROBE:
            dv = {"profil": _entier_ou_none(donnee.get("dv_profile")),
                  "compat": _entier_ou_none(donnee.get("dv_bl_signal_compatibility_id")),
                  "el": bool(donnee.get("el_present_flag"))}
            break
    duree = _reel_ou_none((donnees.get("format") or {}).get("duration")) or _reel_ou_none(flux.get("duration"))
    return {"codec": str(flux.get("codec_name") or ""), "largeur": int(flux.get("width") or 0),
            "hauteur": int(flux.get("height") or 0), "dv": dv, "ips": _fraction(flux.get("avg_frame_rate"))
            or _fraction(flux.get("r_frame_rate")), "duree_s": duree, "source": "ffprobe"}


CODECS_MKVMERGE = {"V_MPEGH/ISO/HEVC": "hevc", "V_MPEG4/ISO/AVC": "h264", "V_MS/VFW/FOURCC": "vfw", "V_AV1": "av1",
                   "V_VP9": "vp9", "V_MPEG2": "mpeg2video", "V_MPEG1": "mpeg1video"}


def _sonder_par_mkvmerge(film: Path) -> dict:
    sortie = lancer(["mkvmerge", "-J", str(film)], delai=DELAI_SONDE_S, masques={str(film): "le film"}, codes_ok=(0, 1))
    try:
        info = json.loads(sortie)
    except ValueError as exc:
        raise ErreurOutil("mkvmerge a rendu une réponse illisible.") from exc
    if not (info.get("container") or {}).get("recognized", True):
        raise ErreurOutil("mkvmerge ne reconnaît pas le fichier.")
    videos = [t for t in info.get("tracks") or [] if t.get("type") == "video"]
    if not videos:
        raise ErreurOutil("Aucune piste vidéo dans le fichier.")
    prop = videos[0].get("properties") or {}
    largeur, _, hauteur = str(prop.get("pixel_dimensions") or "0x0").partition("x")
    duree_ns = _reel_ou_none((info.get("container") or {}).get("properties", {}).get("duration"))
    duree_image_ns = _reel_ou_none(prop.get("default_duration"))
    return {"codec": CODECS_MKVMERGE.get(str(prop.get("codec_id") or ""), str(prop.get("codec_id") or "").lower()),
            "largeur": _entier_ou_none(largeur) or 0, "hauteur": _entier_ou_none(hauteur) or 0, "dv": "inconnu",
            "ips": (1e9 / duree_image_ns) if duree_image_ns else None,
            "duree_s": (duree_ns / 1e9) if duree_ns else None, "source": "mkvmerge"}


def _reel_ou_none(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x > 0 else None


def _fraction(v) -> float | None:
    try:
        a, _, b = str(v).partition("/")
        x = float(a) / float(b or 1)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return x if x > 0 else None


def _entier_ou_none(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def extraire_l5(film: Path, travail: Path, delai: float | None = None) -> tuple[dict, int | None]:
    """Lit la RPU du film (lecture complète) et exporte ses zones utiles L5. Les fichiers temporaires restent dans
    `travail` (jamais à côté du film) ; l'appelant le supprime. Rend (JSON de l'export, nombre d'images).
    Aucune RPU : PasDeRpu. Délai : selon la taille du film (delai_selon_taille) si non donné."""
    masques = {str(film): "le film", str(travail): "le dossier de travail"}
    rpu, l5 = travail / "rpu.bin", travail / "l5.json"
    if delai is None:
        delai = delai_selon_taille(film.stat().st_size)
    try:
        lancer(["dovi_tool", "extract-rpu", str(film), "-o", str(rpu)], cwd=travail, masques=masques, delai=delai)
    except FichierIllisible:
        raise
    except ErreurOutil as exc:
        if "No RPU" in str(exc):
            raise PasDeRpu("Aucune RPU dans le fichier.") from exc
        raise
    if not rpu.is_file() or rpu.stat().st_size == 0:
        raise PasDeRpu("Aucune RPU dans le fichier.")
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


# ---------------------------------------------------------------- mesure des bandes (avenant § B.7)

_CROP = re.compile(r"crop=(\d+):(\d+):(\d+):(\d+)")


def instants_de_mesure(duree_s: float | None, nombre: int = INSTANTS_MESURE) -> list[float]:
    """`nombre` instants régulièrement répartis de 5 % à 95 % de la durée."""
    if not duree_s or duree_s <= 0:
        return []
    if nombre == 1:
        return [duree_s / 2]
    return [duree_s * (0.05 + 0.9 * i / (nombre - 1)) for i in range(nombre)]


def instants_par_plage(l5: dict | None, ips: float | None, duree_s: float | None) -> list[float]:
    """Un instant au milieu de chaque plage de zone utile (une plage courte et fautive ne passe pas entre les 20 instants
    réguliers ; constat 8 d'Ultron, 12/12/2026)."""
    if not ips:
        return []
    instants = []
    for debut, fin, _ident in lire_plages(l5):
        t = (debut + fin) / 2 / ips
        if duree_s is None or t < duree_s:
            instants.append(t)
    return instants


def mesurer_bandes(film: Path, largeur: int, hauteur: int, duree_s: float | None, ips: float | None,
                   l5: dict | None = None) -> list[dict]:
    """Mesure les vraies bandes noires à 20 instants réguliers, plus le milieu de chaque plage L5 (ffmpeg cropdetect,
    priorité basse, lecture seule). Rend [{t, image, haut, bas, image_larg, image_haut}] ; un instant illisible est absent.
    À chaque instant : médiane des IMAGES_MESURE images (une coupe ou une image isolée ne fausse pas la mesure)."""
    mesures: list[dict] = []
    masques = {str(film): "le film"}
    instants = sorted(set(round(t, 3) for t in instants_de_mesure(duree_s) + instants_par_plage(l5, ips, duree_s)))
    for t in instants:
        try:
            texte = lancer(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "info", "-ss", f"{t:.3f}", "-i", str(film),
                            "-map", "0:v:0", "-an", "-sn", "-dn", "-frames:v", str(IMAGES_MESURE), "-vf", FILTRE_MESURE,
                            "-f", "null", "-"], delai=DELAI_MESURE_S, masques=masques, sortie_erreur=True)
        except ErreurOutil:
            continue
        crops = [tuple(int(x) for x in m.groups()) for m in _CROP.finditer(texte)]
        if not crops:
            continue
        w = int(statistics.median(c[0] for c in crops))
        h = int(statistics.median(c[1] for c in crops))
        y = int(statistics.median(c[3] for c in crops))
        mesures.append({"t": round(t, 3), "image": int(round(t * ips)) if ips else 0, "haut": max(0, y),
                        "bas": max(0, hauteur - h - y), "image_larg": w, "image_haut": h})
    return mesures
