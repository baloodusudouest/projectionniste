"""Langue des pistes d'un film (0.3.0) : VFF, VFQ seul, ou sans piste française. Règles pures, plus la lecture des pistes.

Pourquoi : Radarr accepte depuis le 12/12/2026 une sortie « MULTi » comme VFF quand son nom ne porte aucune marque
québécoise. Seul le fichier dit la vérité : ses pistes audio (étiquette IETF `fr-CA` / `fr-FR`, titre de piste).

Choix du propriétaire (cadrage du 12/12/2026) :
- une piste française sans région ni titre parlant (`fre`, `fra`, `fr`) est **considérée VFF** ;
- VFF et VFQ ensemble : VFF (la piste VFF est là) ;
- « VFQ seul » : au moins une piste française québécoise et aucune piste comptée VFF.

La lecture passe par `mkvmerge -J` (il expose `language_ietf`, que ffprobe ne donne pas), puis par ffprobe pour un
fichier que mkvmerge ne lit pas (MP4…). Aucune écriture : le film n'est ouvert qu'en lecture, en-têtes seulement.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .outils import ErreurOutil, lancer

DELAI_LECTURE_S = 300

VFF = "vff"
VFQ = "vfq"                      # VFQ seul : aucune piste VFF
SANS_FR = "sans_fr"              # aucune piste audio française
ETATS_LANGUE = {VFF: "VFF", VFQ: "VFQ seul", SANS_FR: "Sans piste française"}

CODES_FR = {"fre", "fra", "fr"}
# Titre de piste : on compare sans accents ni casse, mot entier (« CA » seul ne compte pas dans un titre : trop court).
_MOTS_VFQ = re.compile(r"\b(vfq|vq|quebec|quebecois|quebecoise|canadien|canadienne|canadian|canada|fr[-_ ]?ca)\b")
_MOTS_VFF = re.compile(r"\b(vff|vf2|vfi|truefrench|france|parisien|fr[-_ ]?fr|european|europeen|europe)\b")
# Sous-titres français voisins : « Film.fr.srt », « Film.fre.forced.srt », « Film.french.ass »…
_SOUS_TITRES_VOISINS = re.compile(r"\.(fr|fre|fra|french|fr-fr|fr-ca)(\.[a-z]+)*\.(srt|ass|ssa|sub|vtt|sup)$", re.IGNORECASE)


@dataclass(frozen=True)
class Piste:
    genre: str                   # « audio » ou « sous-titres »
    langue: str = ""             # code ISO 639 (fre, fra, fr, eng…)
    ietf: str = ""               # étiquette IETF (fr-CA, fr-FR…) quand le fichier la porte
    titre: str = ""
    force: bool = False          # sous-titres « forcés » (passages étrangers seulement)


@dataclass
class Lecture:
    audio: list[Piste] = field(default_factory=list)
    sous_titres: list[Piste] = field(default_factory=list)
    source: str = ""             # « mkvmerge » ou « ffprobe »


def _simple(texte: str) -> str:
    sans_accents = unicodedata.normalize("NFKD", texte or "").encode("ascii", "ignore").decode()
    return sans_accents.lower()


def est_francaise(p: Piste) -> bool:
    langue = (p.langue or "").lower()
    ietf = (p.ietf or "").lower()
    return langue in CODES_FR or ietf == "fr" or ietf.startswith("fr-")


def nature_piste(p: Piste) -> str | None:
    """« vfq », « vff » ou None (pas une piste française). L'étiquette IETF l'emporte sur le titre : `fr-CA` est
    québécois même si le titre dit « Français », `fr-FR` est VFF. Sans région : le titre décide, et sans titre parlant
    la piste compte comme VFF (choix du propriétaire)."""
    if not est_francaise(p):
        return None
    ietf = (p.ietf or "").lower()
    if ietf.startswith("fr-ca"):
        return VFQ
    if ietf.startswith("fr-") and not ietf.startswith("fr-ca"):
        return VFF
    titre = _simple(p.titre)
    if _MOTS_VFQ.search(titre) and not _MOTS_VFF.search(titre):
        return VFQ
    return VFF


def classer(audio: list[Piste]) -> tuple[str, list[str]]:
    """État de langue d'un film et ses raisons (lisibles, sans chemin)."""
    natures = [nature_piste(p) for p in audio if p.genre == "audio"]
    vff = natures.count(VFF)
    vfq = natures.count(VFQ)
    if vff:
        if vfq:
            return VFF, [f"Piste VFF présente ({vff}), avec {vfq} piste{'s' if vfq > 1 else ''} québécoise{'s' if vfq > 1 else ''}."]
        return VFF, [f"Piste{'s' if vff > 1 else ''} française{'s' if vff > 1 else ''} comptée{'s' if vff > 1 else ''} VFF : {vff}."]
    if vfq:
        return VFQ, [f"Seulement du québécois : {vfq} piste{'s' if vfq > 1 else ''} française{'s' if vfq > 1 else ''}, "
                     "toutes marquées fr-CA ou VFQ dans leur titre."]
    return SANS_FR, ["Aucune piste audio française."]


def sous_titres_francais(lecture: Lecture, film: Path | None = None) -> bool:
    """Des sous-titres français complets (pas seulement forcés) sont-ils là : dans le fichier, ou à côté (.fr.srt…) ?"""
    for p in lecture.sous_titres:
        if est_francaise(p) and not p.force:
            return True
    if film is not None:
        try:
            voisins = [f.name for f in Path(film).parent.iterdir() if f.is_file()]
        except OSError:
            return False
        souche = Path(film).stem.lower()
        for nom in voisins:
            if nom.lower().startswith(souche) and _SOUS_TITRES_VOISINS.search(nom) and ".forced." not in nom.lower():
                return True
    return False


# ================================================================ lecture des pistes

def _pistes_mkvmerge(donnees: dict) -> Lecture:
    lecture = Lecture(source="mkvmerge")
    for t in donnees.get("tracks") or []:
        genre = {"audio": "audio", "subtitles": "sous-titres"}.get(str(t.get("type") or ""))
        if not genre:
            continue
        prop = t.get("properties") or {}
        piste = Piste(genre=genre, langue=str(prop.get("language") or ""), ietf=str(prop.get("language_ietf") or ""),
                      titre=str(prop.get("track_name") or ""), force=bool(prop.get("forced_track")))
        (lecture.audio if genre == "audio" else lecture.sous_titres).append(piste)
    return lecture


def _pistes_ffprobe(donnees: dict) -> Lecture:
    lecture = Lecture(source="ffprobe")
    for s in donnees.get("streams") or []:
        genre = {"audio": "audio", "subtitle": "sous-titres"}.get(str(s.get("codec_type") or ""))
        if not genre:
            continue
        tags = {str(k).lower(): str(v) for k, v in (s.get("tags") or {}).items()}
        dispo = s.get("disposition") or {}
        piste = Piste(genre=genre, langue=tags.get("language", ""), titre=tags.get("title", ""),
                      force=bool(dispo.get("forced")))
        (lecture.audio if genre == "audio" else lecture.sous_titres).append(piste)
    return lecture


def lire_pistes(film: Path) -> Lecture:
    """Pistes audio et de sous-titres du film. mkvmerge d'abord (étiquette IETF), ffprobe pour les autres formats.
    Les deux échouent : ErreurOutil (message court, sans chemin)."""
    masques = {str(film): "le film"}
    try:
        sortie = lancer(["mkvmerge", "-J", str(film)], masques=masques, delai=DELAI_LECTURE_S, codes_ok=(0, 1))
        donnees = json.loads(sortie)
        if donnees.get("tracks"):
            return _pistes_mkvmerge(donnees)
    except (ErreurOutil, ValueError) as exc:
        if isinstance(exc, ErreurOutil) and "introuvable" in str(exc):
            raise
    try:
        sortie = lancer(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(film)],
                        masques=masques, delai=DELAI_LECTURE_S)
        return _pistes_ffprobe(json.loads(sortie))
    except ValueError:
        raise ErreurOutil("ffprobe a rendu une réponse illisible.") from None
