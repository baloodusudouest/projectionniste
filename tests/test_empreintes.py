"""0.5.1 : comparaison des empreintes (framemd5) piste par piste. Pur : aucun outil, aucun fichier réel.

Ce qui doit passer : même contenu, entrelacement différent, horodatage du son ou des sous-titres décalé d'1 ms
ou jusqu'à 5 ms (0.5.2 : mkvmerge réarrondit le son, 2 ms constatés sur de vrais films). Ce qui doit rester refusé :
tout le reste.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app import correction

ENTETE = """#format: frame checksums
#version: 2
#hash: MD5
#tb 0: 1/1000
#media_type 0: video
#codec_id 0: hevc
#tb 1: 1/1000
#media_type 1: audio
#codec_id 1: truehd
#tb 2: 1/1000
#media_type 2: subtitle
#codec_id 2: subrip
"""


def paquets():
    video = [("0", 0, 42 * i, 5000 + i, f"v{i}") for i in range(10)]
    son = [("1", 0, i * 5 // 6, 40, f"a{i}") for i in range(500)]   # 1/1200 s arrondi à la ms
    st = [("2", 0, 100, 12, "s0"), ("2", 0, 300, 15, "s1")]
    return video, son, st


def texte(lignes):
    return ENTETE + "".join(f"{p}, {d}, {t}, 1, {taille}, {h}\n" for p, d, t, taille, h in lignes)


def lire(tmp_path: Path, nom: str, contenu: str, monkeypatch) -> dict:
    fichier = tmp_path / nom
    fichier.write_text(contenu, encoding="utf-8")
    monkeypatch.setattr(correction, "lancer", lambda *a, **k: "")
    return correction._framemd5(Path("film.mkv"), fichier, {}, 10)


@pytest.fixture()
def origine(tmp_path, monkeypatch):
    v, a, s = paquets()
    return lire(tmp_path, "o.framemd5", texte(v + a + s), monkeypatch)


def comparer(tmp_path, monkeypatch, origine, v, a, s, ordre=None):
    lignes = ordre(v, a, s) if ordre else v + a + s
    return correction._comparer_empreintes(origine, lire(tmp_path, "s.framemd5", texte(lignes), monkeypatch))


def test_identique(tmp_path, monkeypatch, origine):
    assert comparer(tmp_path, monkeypatch, origine, *paquets()) is None


def test_entrelacement_different_accepte(tmp_path, monkeypatch, origine):
    assert comparer(tmp_path, monkeypatch, origine, *paquets(), ordre=lambda v, a, s: s + a + v) is None


def test_son_decale_d_une_ms_accepte(tmp_path, monkeypatch, origine):
    v, a, s = paquets()
    a = [(p, d, t + 1 if i % 6 == 5 else t, taille, h) for i, (p, d, t, taille, h) in enumerate(a)]
    assert comparer(tmp_path, monkeypatch, origine, v, a, s) is None


def test_son_decale_de_5_ms_accepte(tmp_path, monkeypatch, origine):
    """0.5.2 : vrais films refusés à 2 ms (Last Action Hero, The Mandalorian and Grogu)."""
    v, a, s = paquets()
    a = [(p, d, t + (i % 3) * 2 + (1 if i == 250 else 0), taille, h) for i, (p, d, t, taille, h) in enumerate(a)]
    assert comparer(tmp_path, monkeypatch, origine, v, a, s) is None


def test_sous_titres_decales_d_une_ms_acceptes(tmp_path, monkeypatch, origine):
    v, a, s = paquets()
    s = [(p, d, t + 1, taille, h) for p, d, t, taille, h in s]
    assert comparer(tmp_path, monkeypatch, origine, v, a, s) is None


@pytest.mark.parametrize("cas, attendu", [
    ("image_changee", "piste 0 (image) : paquet 4 au contenu différent"),
    ("image_decalee", "piste 0 (image) : décalée jusqu'à 1 ms (paquet 4), tolérance 0 ms"),
    ("image_perdue", "piste 0 (image) : 10 paquets dans l'original, 9 dans la sortie"),
    ("son_change", "piste 1 (son) : paquet 7 au contenu différent"),
    ("son_taille", "piste 1 (son) : paquet 7 au contenu différent"),
    ("son_decale", "piste 1 (son) : décalée jusqu'à 9 ms (paquet 300), tolérance 5 ms"),
    ("son_perdu", "piste 1 (son) : 500 paquets dans l'original, 499 dans la sortie"),
    ("son_inverse", "piste 1 (son) : paquet 1 au contenu différent"),
    ("piste_perdue", "3 pistes lues dans l'original, 2 dans la sortie"),
])
def test_ecarts_refuses(tmp_path, monkeypatch, origine, cas, attendu):
    v, a, s = paquets()
    if cas == "image_changee":
        v[3] = (*v[3][:4], "autre")
    elif cas == "image_decalee":
        v[3] = (v[3][0], v[3][1], v[3][2] + 1, *v[3][3:])
    elif cas == "image_perdue":
        v = v[:-1]
    elif cas == "son_change":
        a[6] = (*a[6][:4], "autre")
    elif cas == "son_taille":
        a[6] = (*a[6][:3], 41, a[6][4])
    elif cas == "son_decale":
        a[6] = (a[6][0], a[6][1], a[6][2] + 6, *a[6][3:])
        a[299] = (a[299][0], a[299][1], a[299][2] - 9, *a[299][3:])
    elif cas == "son_perdu":
        a = a[:-1]
    elif cas == "son_inverse":
        a = a[::-1]
    elif cas == "piste_perdue":
        s = []
    assert comparer(tmp_path, monkeypatch, origine, v, a, s) == attendu


def test_rattrapage_0_5_1(tmp_path):
    """Les films refusés à tort (ou arrêtés en pleine correction) redeviennent « à corriger », une seule fois ; les
    autres échecs restent."""
    import json

    from app.base import Base
    base = Base(tmp_path / "p.db")
    base.synchroniser({f"/films/{n}.mkv": (100 + n, 1, f"Film {n}") for n in range(4)})
    raisons = ["Contrôle rouge : les images ou le son diffèrent de l'original.",
               "Appli arrêtée pendant la correction : rien n'a été remplacé.",
               "Contrôle rouge : la zone utile relue n'est pas à zéro."]
    for film_id, raison in enumerate(raisons, start=1):
        base.marquer_film(film_id, "echec_correction", [raison])
    assert base.rattrapage_0_5_1() == 2
    etats = {f: base.film(f)["etat"] for f in (1, 2, 3, 4)}
    assert etats[1] == etats[2] == "a_corriger" and etats[3] == "echec_correction" and etats[4] != "a_corriger"
    assert "0.5.1" in json.loads(base.film(1)["raisons"])[0]
    base.marquer_film(1, "echec_correction", [raisons[0]])         # nouvel échec après coup : on ne repasse pas
    assert base.rattrapage_0_5_1() == 0 and base.film(1)["etat"] == "echec_correction"


def test_rattrapage_0_5_2(tmp_path):
    """Refus à 2–5 ms de la 0.5.1 et corrections arrêtées : « à corriger », une seule fois ; le reste ne bouge pas."""
    from app.base import Base
    base = Base(tmp_path / "p.db")
    base.synchroniser({f"/films/{n}.mkv": (100 + n, 1, f"Film {n}") for n in range(5)})
    base.rattrapage_0_5_1()                                         # déjà passé au démarrage de la 0.5.1
    raisons = ["Contrôle rouge : les images ou le son diffèrent de l'original (piste 1 (son) : paquet 12192 décalé de 2 ms).",
               "Appli arrêtée pendant la correction : rien n'a été remplacé.",
               "Contrôle rouge : les images ou le son diffèrent de l'original (piste 3 (son) : paquet 2 décalé de 40 ms).",
               "Contrôle rouge : les images ou le son diffèrent de l'original (piste 1 (son) : paquet 7 au contenu différent).",
               "Contrôle rouge : les images ou le son diffèrent de l'original (piste 0 (image) : paquet 4 décalé de 1 ms)."]
    for film_id, raison in enumerate(raisons, start=1):
        base.marquer_film(film_id, "echec_correction", [raison])
    assert base.rattrapage_0_5_2() == 2
    assert [base.film(f)["etat"] for f in range(1, 6)] == ["a_corriger", "a_corriger", "echec_correction",
                                                          "echec_correction", "echec_correction"]
    base.marquer_film(1, "echec_correction", [raisons[0]])
    assert base.rattrapage_0_5_2() == 0 and base.film(1)["etat"] == "echec_correction"
