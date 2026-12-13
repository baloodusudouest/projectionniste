"""Palier 2 : correction de vrais petits fichiers Dolby Vision fabriqués (avenant 0.2.0 § C, critères de fin 4 à 6).

Un faux Plex en mémoire, une fausse corbeille #recycle dans un dossier temporaire. Aucun réseau, aucun titre réel.
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import time
from pathlib import Path

import pytest

from app import correction, main
from app.base import Base
from tests.aides import connecter, demarrer
from tests.fabrique import Fabrique, outils_presents

pytestmark = pytest.mark.skipif(not outils_presents(), reason="dovi_tool, ffmpeg, ffprobe ou mkvmerge absents")


class FauxPlex:
    def __init__(self, lectures=()):
        self.lectures = {str(x) for x in lectures}
        self.actualises: list[str] = []
        self.regle = True

    def en_lecture(self, chemin):
        return str(chemin) in self.lectures

    def actualiser(self, dossier):
        self.actualises.append(str(dossier))
        return "1"

    def essai(self):
        return True, "Répond."


def film_complet(fab: Fabrique, chemin: Path, truehd: bool = False) -> Path:
    """Film DV 8.1 recadré à zone utile fausse, avec une piste son, des sous-titres et un chapitre.
    truehd=True : une piste TrueHD en plus (paquets de 1/1200 s), comme les vrais Remux : mkvmerge en recalcule les
    horodatages au remultiplexage (écart d'1 ms sur certains paquets, contenu identique) et l'entrelacement change."""
    tmp = chemin.parent / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    video = fab.film(tmp / "video.mkv", 640, 268, l5=[(37, 37), (0, 0)])
    son = tmp / "son.mka"
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                    "-c:a", "aac", str(son)], check=True)
    sons = [str(son)]
    if truehd:
        thd = tmp / "son-truehd.mka"
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "sine=frequency=660:duration=1:sample_rate=48000", "-ac", "2", "-c:a", "truehd", "-strict", "-2",
                        str(thd)], check=True)
        sons += ["--language", "0:en", str(thd)]
    srt = tmp / "st.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:00,800\nBonjour\n", encoding="utf-8")
    chap = tmp / "chap.txt"
    chap.write_text("CHAPTER01=00:00:00.000\nCHAPTER01NAME=Début\n", encoding="utf-8")
    subprocess.run(["mkvmerge", "-q", "-o", str(chemin), "--language", "0:en", "--track-name", "0:Vidéo", str(video),
                    "--language", "0:fr", *sons, "--language", "0:fr", "--forced-display-flag", "0:yes", str(srt),
                    "--chapters", str(chap)], check=True)
    for f in tmp.iterdir():
        f.unlink()
    tmp.rmdir()
    os.chmod(chemin, 0o640)
    return chemin


@pytest.fixture()
def installation(tmp_path):
    fab = Fabrique(tmp_path / "fabrique")
    racine = tmp_path / "films"
    film = film_complet(fab, racine / "Film témoin (2030)" / "Film témoin (2030) WEBDL-2160p.mkv")
    (racine / "#recycle").mkdir()
    base = Base(tmp_path / "donnees" / "p.db")
    st = film.stat()
    base.synchroniser({str(film): (st.st_size, st.st_mtime_ns, "Film témoin (2030)")})
    with base.transaction() as c:
        c.execute("UPDATE films SET etat = 'a_corriger'")
    ligne = base.film(1)
    return {"fab": fab, "racine": racine, "film": film, "base": base, "ligne": ligne, "tmp": tmp_path}


@pytest.fixture(autouse=True)
def plancher_bas(monkeypatch):
    monkeypatch.setattr(correction, "PLANCHER_OCTETS", 0)


def l5_du(fichier: Path, dossier: Path) -> list[tuple[int, int]]:
    rpu, l5 = dossier / "r.bin", dossier / "l5.json"
    subprocess.run(["dovi_tool", "extract-rpu", "-i", str(fichier), "-o", str(rpu)], check=True, capture_output=True)
    subprocess.run(["dovi_tool", "export", "-i", str(rpu), "-d", f"level5={l5}"], check=True, capture_output=True)
    presets = json.loads(l5.read_text())["active_area"]["presets"]
    return sorted((p["top"], p["bottom"]) for p in presets)


def test_correction_complete(installation):
    i = installation
    origine = i["film"].stat()
    plex = FauxPlex()
    cid = i["base"].ouvrir_correction(i["ligne"])
    r = correction.corriger(i["ligne"], i["racine"], i["base"], plex, cid)
    assert r["ok"] is True and r["etat"] == "corrige", r
    # l'original est dans la corbeille, intact (même inode), le nouveau film à sa place
    dans_corbeille = i["racine"] / "#recycle" / "Film témoin (2030)" / "Film témoin (2030) WEBDL-2160p.mkv"
    assert dans_corbeille.stat().st_ino == origine.st_ino and dans_corbeille.stat().st_size == origine.st_size
    assert i["film"].stat().st_ino != origine.st_ino
    assert stat.S_IMODE(i["film"].stat().st_mode) == 0o640                          # droits recopiés
    assert dans_corbeille.stat().st_mtime > time.time() - 120                       # daté du jour (corbeille DSM)
    assert l5_du(i["film"], i["tmp"]) == [(0, 0)]
    assert l5_du(dans_corbeille, i["tmp"]) == [(0, 0), (37, 37)]
    # mêmes pistes, langues, drapeaux et chapitre
    info = json.loads(subprocess.run(["mkvmerge", "-J", str(i["film"])], capture_output=True, text=True).stdout)
    assert [t["type"] for t in info["tracks"]] == ["video", "audio", "subtitles"]
    assert info["tracks"][2]["properties"]["forced_track"] is True and info["chapters"][0]["num_entries"] == 1
    # base, journal, Plex, dossier de travail
    film = i["base"].film(1)
    assert film["etat"] == "corrige" and film["taille"] == i["film"].stat().st_size
    assert plex.actualises == [str(i["film"].parent)]
    journal = i["base"].corrections()[0]
    assert journal["etat"] == "fait" and journal["corbeille"] == str(dans_corbeille)
    assert list((i["racine"] / ".projectionniste").iterdir()) == []


def test_meme_nom_dans_la_corbeille_ne_l_ecrase_pas(installation):
    i = installation
    deja = i["racine"] / "#recycle" / "Film témoin (2030)" / "Film témoin (2030) WEBDL-2160p.mkv"
    deja.parent.mkdir(parents=True)
    deja.write_bytes(b"ancienne version")
    cid = i["base"].ouvrir_correction(i["ligne"])
    assert correction.corriger(i["ligne"], i["racine"], i["base"], FauxPlex(), cid)["ok"] is True
    assert deja.read_bytes() == b"ancienne version"
    assert len(list(deja.parent.iterdir())) == 2


@pytest.mark.parametrize("cas", ["lecture", "sans_corbeille", "modifie", "lien", "place"])
def test_refus_et_echecs_laissent_l_original(installation, monkeypatch, cas):
    i = installation
    avant = (i["film"].stat().st_ino, i["film"].read_bytes())
    plex = FauxPlex()
    ligne = i["ligne"]
    if cas == "lecture":
        plex.lectures = {str(i["film"])}
    elif cas == "sans_corbeille":
        (i["racine"] / "#recycle").rmdir()
    elif cas == "modifie":
        reel = correction._framemd5

        def toucher(fichier, *a, **k):          # Radarr réécrit le film pendant les contrôles
            os.utime(i["film"], ns=(1, 1))
            return reel(fichier, *a, **k)
        monkeypatch.setattr(correction, "_framemd5", toucher)
    elif cas == "lien":
        cible = i["tmp"] / "ailleurs.mkv"
        os.replace(i["film"], cible)
        os.symlink(cible, i["film"])
        st = os.stat(i["film"])
        with i["base"].transaction() as c:
            c.execute("UPDATE films SET taille = ?, mtime_ns = ?", (st.st_size, st.st_mtime_ns))
        ligne = i["base"].film(1)
        avant = (cible.stat().st_ino, cible.read_bytes())
    elif cas == "place":
        monkeypatch.setattr(correction, "place_libre", lambda d: 10)
    cid = i["base"].ouvrir_correction(ligne)
    r = correction.corriger(ligne, i["racine"], i["base"], plex, cid)
    assert r["ok"] is False and r["etat"] == "echec_correction" and r["raisons"]
    reel = i["tmp"] / "ailleurs.mkv" if cas == "lien" else i["film"]
    assert (reel.stat().st_ino, reel.read_bytes()) == avant                         # l'original n'a pas bougé
    corbeille = i["racine"] / "#recycle"
    assert not corbeille.exists() or not any(p.is_file() for p in corbeille.rglob("*"))
    assert i["base"].film(1)["etat"] == "echec_correction"
    assert not (i["racine"] / ".projectionniste").exists() or list((i["racine"] / ".projectionniste").iterdir()) == []


def test_correction_avec_truehd(tmp_path):
    """0.5.1 : sur les vrais films (TrueHD), le contrôle des empreintes refusait tout alors que rien n'avait changé."""
    fab = Fabrique(tmp_path / "fabrique")
    racine = tmp_path / "films"
    film = film_complet(fab, racine / "Film témoin (2030)" / "Film témoin (2030) Remux-2160p.mkv", truehd=True)
    (racine / "#recycle").mkdir()
    base = Base(tmp_path / "donnees" / "p.db")
    st = film.stat()
    base.synchroniser({str(film): (st.st_size, st.st_mtime_ns, "Film témoin (2030)")})
    with base.transaction() as c:
        c.execute("UPDATE films SET etat = 'a_corriger'")
    ligne = base.film(1)
    cid = base.ouvrir_correction(ligne)
    r = correction.corriger(ligne, racine, base, FauxPlex(), cid)
    assert r["ok"] is True and r["etat"] == "corrige", r
    info = json.loads(subprocess.run(["mkvmerge", "-J", str(film)], capture_output=True, text=True).stdout)
    assert [t["codec"] for t in info["tracks"] if t["type"] == "audio"][1].startswith("TrueHD")


def test_controle_rouge_laisse_l_original(installation, monkeypatch):
    i = installation
    avant = i["film"].stat().st_ino
    monkeypatch.setattr(correction, "_l5_nul", lambda *a: False)
    cid = i["base"].ouvrir_correction(i["ligne"])
    r = correction.corriger(i["ligne"], i["racine"], i["base"], FauxPlex(), cid)
    assert r["ok"] is False and "zone utile" in r["raisons"][0]
    assert i["film"].stat().st_ino == avant


def test_crash_au_remplacement_puis_reprise(installation, monkeypatch):
    """os.replace échoue (appli tuée) : au redémarrage, le lien de corbeille est retiré, l'original est en place."""
    i = installation
    avant = i["film"].stat().st_ino

    def crash(a, b):
        raise KeyboardInterrupt
    monkeypatch.setattr(correction.os, "replace", crash)
    cid = i["base"].ouvrir_correction(i["ligne"])
    with pytest.raises(KeyboardInterrupt):
        correction.corriger(i["ligne"], i["racine"], i["base"], FauxPlex(), cid)
    monkeypatch.undo()
    assert i["base"].corrections_pendantes()[0]["etat"] == "remplacement"
    messages = correction.reprendre(i["base"], i["racine"])
    assert messages and i["film"].stat().st_ino == avant
    assert not any(p.is_file() for p in (i["racine"] / "#recycle").rglob("*"))
    assert i["base"].corrections_pendantes() == []
    assert not (i["racine"] / ".projectionniste").exists() or list((i["racine"] / ".projectionniste").iterdir()) == []


def test_reprise_apres_remplacement_fait(installation):
    i = installation
    cid = i["base"].ouvrir_correction(i["ligne"])
    i["base"].noter_correction(cid, etat="remplacement", ino_sortie=i["film"].stat().st_ino)
    correction.reprendre(i["base"], i["racine"])
    assert i["base"].film(1)["etat"] == "corrige" and i["base"].corrections()[0]["etat"] == "fait"


# ---------------------------------------------------------------- API

def test_api_bouton_refus_puis_correction(installation, tmp_path):
    i = installation
    from app.config import Config
    main.ETAT.clear()
    main.ETAT["cfg"] = Config(password="mot-de-passe-de-test", data=tmp_path / "appli2", static=tmp_path / "s",
                              attente_connexion=False, films_root=i["racine"], taches_de_fond=False, lecture_seule=False)
    plex = FauxPlex()
    main.ETAT["plex"] = plex
    from fastapi.testclient import TestClient
    with TestClient(main.app) as c:
        connecter(c)
        c.post("/api/parcours")
        with main.ETAT["base"].transaction() as t:
            t.execute("UPDATE films SET etat = 'a_corriger'")
        film = c.get("/api/films").json()["films"][0]
        voir = c.get(f"/api/films/{film['id']}/correction").json()
        assert voir["possible"] is True and voir["minutes"] >= 1, voir
        # garde : autre site, pas de JSON, mauvaise signature
        assert c.post(f"/api/films/{film['id']}/corriger", json={"signature": film["signature"]},
                      headers={"Origin": "http://ailleurs.exemple"}).status_code == 403
        assert c.post(f"/api/films/{film['id']}/corriger", json={"signature": film["signature"]},
                      headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        assert c.post(f"/api/films/{film['id']}/corriger", content="x",
                      headers={"Content-Type": "text/plain"}).status_code == 415
        assert c.post(f"/api/films/{film['id']}/corriger", json={"signature": "0-0"}).status_code == 409
        r = c.post(f"/api/films/{film['id']}/corriger", json={"signature": film["signature"]})
        assert r.status_code == 200, r.text
        assert r.json()["en_file"] is False and r.json()["message"] == "Correction lancée."
        fin = time.time() + 120          # 0.5.0 : la demande passe par la file, le travailleur la prend aussitôt
        while time.time() < fin:
            corr = c.get("/api/resume").json()["corrections"]
            if not corr["en_cours"] and not corr["file"]["films"]:
                break
            time.sleep(0.2)
        f = c.get("/api/films").json()["films"][0]
        assert f["etat"] == "corrige", f
        assert c.post(f"/api/films/{film['id']}/vu", json={}).json()["vus"] == 1
        assert c.get("/api/resume").json()["corrections"]["vus_projecteur"] == 1
        assert c.get("/api/corrections").json()["corrections"][0]["etat"] == "fait"
    main.ETAT.clear()


def test_api_lecture_seule_refuse(installation, tmp_path):
    i = installation
    with demarrer(tmp_path / "appli", i["racine"]) as c:     # Config de démonstration : lecture seule
        connecter(c)
        c.post("/api/parcours")
        with main.ETAT["base"].transaction() as t:
            t.execute("UPDATE films SET etat = 'a_corriger'")
        film = c.get("/api/films").json()["films"][0]
        voir = c.get(f"/api/films/{film['id']}/correction").json()
        assert voir["possible"] is False and any("Lecture seule" in r for r in voir["refus"])
        assert c.post(f"/api/films/{film['id']}/corriger", json={"signature": film["signature"]}).status_code == 409
    main.ETAT.clear()


def test_blocage_apres_echec_puis_rearmement(installation, tmp_path):
    i = installation
    from app.config import Config
    main.ETAT.clear()
    main.ETAT["cfg"] = Config(password="mot-de-passe-de-test", data=tmp_path / "appli3", static=tmp_path / "s",
                              attente_connexion=False, films_root=i["racine"], taches_de_fond=False, lecture_seule=False)
    main.ETAT["plex"] = FauxPlex()
    from fastapi.testclient import TestClient
    with TestClient(main.app) as c:
        connecter(c)
        main.ETAT["base"].ecrire_meta("corrections_bloquees", "oui")
        assert any("Réarmer" in r for r in c.get("/api/resume").json()["corrections"]["refus"])
        assert c.post("/api/corrections/rearmer", json={}).status_code == 200
        assert c.get("/api/resume").json()["corrections"]["bloquees"] is False
    main.ETAT.clear()
