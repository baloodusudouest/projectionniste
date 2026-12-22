"""0.3.0 : règles de langue (pures) et lecture réelle des pistes par mkvmerge sur de petits fichiers fabriqués."""
from __future__ import annotations

import shutil
import subprocess
import wave
from pathlib import Path

import pytest

from app.langue import SANS_FR, VFF, VFQ, Lecture, Piste, classer, lire_pistes, nature_piste, sous_titres_francais


def a(langue="fre", ietf="", titre=""):
    return Piste("audio", langue, ietf, titre)


@pytest.mark.parametrize("piste, attendu", [
    (a("fre", "fr-CA"), VFQ),
    (a("fre", "fr-CA", "Français"), VFQ),            # l'étiquette l'emporte sur le titre
    (a("fre", "fr-FR", "VFQ"), VFF),                 # idem dans l'autre sens
    (a("fre", "fr-BE"), VFF),
    (a("fre", "", "VFQ 5.1"), VFQ),
    (a("fra", "", "Français (Québec)"), VFQ),
    (a("fre", "", "Québécois"), VFQ),
    (a("fre", "", "French Canadian"), VFQ),
    (a("fre", "", "VFF"), VFF),
    (a("fre", "", "TrueFrench DTS"), VFF),
    (a("fre", "", "Français (France) / Canadian"), VFF),   # VFF dans le titre : doute levé en faveur de VFF
    (a("fre", "", ""), VFF),                         # choix du propriétaire : sans précision = VFF
    (a("fr", "fr", "Français"), VFF),
    (a("eng", "en-US", "English"), None),
    (a("eng", "", "VFQ"), None),                     # titre trompeur sur une piste anglaise : pas française
])
def test_nature_piste(piste, attendu):
    assert nature_piste(piste) == attendu


def test_classer():
    assert classer([a("eng"), a("fre", "fr-CA")])[0] == VFQ
    assert classer([a("fre", "fr-CA"), a("fre", "fr-FR")])[0] == VFF          # VFF et VFQ : VFF
    assert classer([a("fre", "", "VFQ"), a("fre", "", "")])[0] == VFF         # VFQ + piste sans précision : VFF
    assert classer([a("eng"), a("jpn")])[0] == SANS_FR
    assert classer([])[0] == SANS_FR
    etat, raisons = classer([a("fre", "fr-CA"), a("fre", "", "VFQ")])
    assert etat == VFQ and "2 pistes" in raisons[0]


def test_sous_titres_francais_dans_le_fichier_ou_a_cote(tmp_path):
    film = tmp_path / "Film (2030)" / "Film (2030).mkv"
    film.parent.mkdir()
    film.write_bytes(b"x")
    vide = Lecture()
    assert not sous_titres_francais(vide, film)
    assert sous_titres_francais(Lecture(sous_titres=[Piste("sous-titres", "fre")]), film)
    assert not sous_titres_francais(Lecture(sous_titres=[Piste("sous-titres", "fre", force=True)]), film)   # forcés seuls
    assert not sous_titres_francais(Lecture(sous_titres=[Piste("sous-titres", "eng")]), film)
    (film.parent / "Film (2030).fr.forced.srt").write_text("1")
    assert not sous_titres_francais(vide, film)
    (film.parent / "Film (2030).fr.srt").write_text("1")
    assert sous_titres_francais(vide, film)
    assert sous_titres_francais(vide, None) is False


# ================================================================ lecture réelle (mkvmerge)

mkv = pytest.mark.skipif(not shutil.which("mkvmerge"), reason="mkvmerge absent")


def _wav(chemin: Path) -> Path:
    with wave.open(str(chemin), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * 800)
    return chemin


def fabriquer(tmp_path: Path, pistes: list[tuple[str, str]], nom="film.mkv") -> Path:
    """Un .mkv audio seul : une piste par (langue IETF, titre)."""
    sortie = tmp_path / nom
    commande = ["mkvmerge", "-q", "-o", str(sortie)]
    for i, (langue, titre) in enumerate(pistes):
        commande += ["--language", f"0:{langue}", "--track-name", f"0:{titre}", str(_wav(tmp_path / f"a{i}.wav"))]
    subprocess.run(commande, check=True, capture_output=True)
    return sortie


@mkv
def test_lecture_mkvmerge_ietf(tmp_path):
    film = fabriquer(tmp_path, [("en", "English"), ("fr-CA", "Français")])
    lecture = lire_pistes(film)
    assert lecture.source == "mkvmerge"
    assert [p.ietf for p in lecture.audio] == ["en", "fr-CA"]
    assert classer(lecture.audio)[0] == VFQ


@mkv
def test_lecture_mkvmerge_multi_vff_vfq(tmp_path):
    film = fabriquer(tmp_path, [("fr-FR", "VFF"), ("fr-CA", "VFQ"), ("en", "VO")])
    assert classer(lire_pistes(film).audio)[0] == VFF


@mkv
def test_lecture_mkvmerge_francais_sans_region(tmp_path):
    film = fabriquer(tmp_path, [("fr", "")])
    assert classer(lire_pistes(film).audio)[0] == VFF
