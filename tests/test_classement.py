"""Classement 0.2.0 (avenant § B) : tolérance de 2 px, Sans DV d'abord, mesure des bandes, échecs mieux nommés,
nouvelle analyse au changement de règles, ordre de la Salle ; et le client Plex. Sans outil ni réseau."""
from __future__ import annotations

import io
import json

import pytest

from app import analyse, outils, regles
from app.base import Base
from app.plex import ErreurPlex, Plex


def hb(*couples):
    return [{"id": i, "left": 0, "right": 0, "top": h, "bottom": b} for i, (h, b) in enumerate(couples)]


# ---------------------------------------------------------------- tolérance (critère 1)

@pytest.mark.parametrize("larg,haut,l5,etat", [
    (3840, 2160, [(276, 277)], "a_verifier"),      # un pixel d'écart : plus « asymétrique »
    (3840, 1608, [(0, 1)], "correct"),             # recadré avec 1 px : invisible
    (3840, 1608, [(1, 1)], "correct"),
    (3840, 1604, [(282, 4)], "a_corriger"),        # vrai cas : 282/4 sur un fichier recadré
    (3840, 2160, [(0, 276)], "a_corriger"),        # format variable à zone fixe
    (3840, 2160, [(276, 279)], "a_corriger"),      # 3 px : au-delà de la tolérance
])
def test_tolerance_de_deux_pixels(larg, haut, l5, etat):
    assert regles.decider(larg, haut, hb(*l5))[0] == etat


def test_cotes_un_pixel_tolere():
    assert regles.decider(3588, 2160, [{"id": 0, "left": 1, "right": 1, "top": 0, "bottom": 0}])[0] == "correct"


# ---------------------------------------------------------------- mesure des bandes (critère 2)

L5_FIXE = {"active_area": {"presets": [{"id": 0, "left": 0, "right": 0, "top": 276, "bottom": 276}], "edits": {"0-999": 0}}}
L5_VARIABLE = {"active_area": {"presets": [{"id": 0, "left": 0, "right": 0, "top": 276, "bottom": 276},
                                           {"id": 1, "left": 0, "right": 0, "top": 0, "bottom": 0}],
                               "edits": {"0-499": 0, "500-999": 1}}}


def m(image, haut, bas, h_img=None, w_img=3840):
    return {"t": image / 24, "image": image, "haut": haut, "bas": bas, "image_larg": w_img,
            "image_haut": h_img if h_img is not None else 2160 - haut - bas}


def test_letterbox_conforme_donne_dv_correct():
    mesures = [m(i * 50, 276, 276) for i in range(20)]
    etat, raisons = regles.decider_avec_mesure("a_verifier", ["x"], 3840, 2160, L5_FIXE, mesures)
    assert etat == "correct" and "conformes" in raisons[0]


def test_scene_plein_cadre_sous_zone_fixe_donne_a_corriger():
    mesures = [m(i * 50, 276, 276) for i in range(19)] + [m(950, 0, 0)]
    etat, raisons = regles.decider_avec_mesure("a_verifier", ["x"], 3840, 2160, L5_FIXE, mesures)
    assert etat == "a_corriger" and "276" in raisons[-1] and "1 instant(s)" in raisons[-1]


def test_zone_variable_conforme_par_plage():
    mesures = [m(i * 50, 276 if i * 50 < 500 else 0, 276 if i * 50 < 500 else 0) for i in range(20)]
    assert regles.decider_avec_mesure("a_verifier", [], 3840, 2160, L5_VARIABLE, mesures)[0] == "correct"


def test_scene_sombre_ecartee_et_mesure_impossible():
    sombres = [m(i * 50, 0, 0, h_img=372) for i in range(20)]          # « image 3840x372 » : écartée
    etat, raisons = regles.decider_avec_mesure("a_verifier", ["règle"], 3840, 2160, L5_FIXE, sombres)
    assert etat == "a_verifier" and raisons[0] == "règle" and "impossible" in raisons[-1]


def test_recadre_a_corriger_garde_sa_raison():
    mesures = [m(i * 50, 0, 0, h_img=1608) for i in range(20)]
    l5 = {"active_area": {"presets": [{"id": 0, "left": 0, "right": 0, "top": 263, "bottom": 263}], "edits": {"0-999": 0}}}
    etat, raisons = regles.decider_avec_mesure("a_corriger", ["Recadré (…)"], 3840, 1608, l5, mesures)
    assert etat == "a_corriger" and raisons[0] == "Recadré (…)" and raisons[1].startswith("Bandes mesurées")


def test_instants_reguliers_et_par_plage():
    t = outils.instants_de_mesure(1000)
    assert len(t) == 20 and t[0] == pytest.approx(50) and t[-1] == pytest.approx(950)
    assert outils.instants_de_mesure(None) == []
    assert outils.instants_par_plage(L5_VARIABLE, 25.0, 100) == [pytest.approx(249.5 / 25), pytest.approx(749.5 / 25)]


# ---------------------------------------------------------------- sans DV d'abord, échecs (critère 1)

def sonde(codec="hevc", dv=None, **k):
    return {"codec": codec, "largeur": 3840, "hauteur": 2160, "dv": dv, "ips": 24.0, "duree_s": 100.0, "source": "ffprobe", **k}


def test_h264_sans_dv_donne_sans_dv(monkeypatch, tmp_path):
    monkeypatch.setattr(analyse, "sonder_video", lambda f: sonde("h264"))
    r = analyse.analyser(tmp_path / "x.mkv", tmp_path)
    assert r["etat"] == "sans_dv"


def test_av1_avec_dv_non_pris_en_charge(monkeypatch, tmp_path):
    monkeypatch.setattr(analyse, "sonder_video", lambda f: sonde("av1", {"profil": 10, "compat": 1, "el": False}))
    r = analyse.analyser(tmp_path / "x.mkv", tmp_path)
    assert r["etat"] == "non_pris_en_charge" and "av1" in r["raisons"][0]


def test_dv_annonce_sans_rpu_donne_sans_dv(monkeypatch, tmp_path):
    monkeypatch.setattr(analyse, "sonder_video", lambda f: sonde(dv={"profil": 8, "compat": 1, "el": False}))

    def sans_rpu(*a, **k):
        raise outils.PasDeRpu("Aucune RPU dans le fichier.")
    monkeypatch.setattr(analyse, "extraire_l5", sans_rpu)
    r = analyse.analyser(tmp_path / "x.mkv", tmp_path)
    assert r["etat"] == "sans_dv" and "RPU" in r["raisons"][0]


def test_fichier_illisible_message_clair(monkeypatch, tmp_path):
    def abime(f):
        raise outils.FichierIllisible(outils.FICHIER_ILLISIBLE)
    monkeypatch.setattr(analyse, "sonder_video", abime)
    r = analyse.analyser(tmp_path / "x.mkv", tmp_path)
    assert r["etat"] == "echec" and r["raisons"] == ["Fichier illisible ou mal formé : à retélécharger."]


def test_ffprobe_en_echec_second_essai_par_mkvmerge(monkeypatch, tmp_path):
    appels = []

    def faux_lancer(commande, **k):
        appels.append(commande[0])
        if commande[0] == "ffprobe":
            raise outils.ErreurOutil("ffprobe a échoué (code 1) : [dvdsub] Picture size 0x0 is invalid")
        return json.dumps({"container": {"recognized": True, "properties": {"duration": 5_000_000_000}},
                           "tracks": [{"type": "video", "properties": {"codec_id": "V_MPEG4/ISO/AVC",
                                                                        "pixel_dimensions": "1920x800"}}]})
    monkeypatch.setattr(outils, "lancer", faux_lancer)
    s = outils.sonder_video(tmp_path / "x.mkv")
    assert appels == ["ffprobe", "mkvmerge"] and s["codec"] == "h264" and s["dv"] == "inconnu"
    assert (s["largeur"], s["hauteur"], s["duree_s"]) == (1920, 800, 5.0)
    monkeypatch.setattr(analyse, "sonder_video", lambda f: s)
    assert analyse.analyser(tmp_path / "x.mkv", tmp_path)["etat"] == "sans_dv"


def test_ffprobe_et_mkvmerge_en_echec_fichier_illisible(monkeypatch, tmp_path):
    def faux_lancer(commande, **k):
        raise outils.ErreurOutil(f"{commande[0]} a échoué (code 2) : Invalid data")
    monkeypatch.setattr(outils, "lancer", faux_lancer)
    with pytest.raises(outils.FichierIllisible):
        outils.sonder_video(tmp_path / "x.mkv")


def test_delai_selon_la_taille():
    go = 1024 ** 3
    assert outils.delai_selon_taille(1 * go) == 30 * 60
    assert outils.delai_selon_taille(20 * go) == 60 * 60
    assert outils.delai_selon_taille(500 * go) == 6 * 3600


# ---------------------------------------------------------------- changement de règles (critère 3), ordre

def test_changement_de_regles_remet_en_file_les_bons_etats(tmp_path):
    b = Base(tmp_path / "b.db")
    vus = {f"/f/{e}.mkv": (1, 1, e) for e in ("a_corriger", "a_verifier", "echec", "npc_h264", "npc_hevc", "correct",
                                             "sans_dv")}
    b.synchroniser(vus)
    with b.transaction() as c:
        for e in ("a_corriger", "a_verifier", "echec", "correct", "sans_dv"):
            c.execute("UPDATE films SET etat = ? WHERE titre = ?", (e, e))
        c.execute("UPDATE films SET etat = 'non_pris_en_charge', codec = 'h264' WHERE titre = 'npc_h264'")
        c.execute("UPDATE films SET etat = 'non_pris_en_charge', codec = 'hevc' WHERE titre = 'npc_hevc'")
    assert b.appliquer_version_regles(2) == 4
    etats = {r["titre"]: r["etat"] for r in b.films(limite=50)[0]}
    assert {t for t, e in etats.items() if e == "en_attente"} == {"a_corriger", "a_verifier", "echec", "npc_h264"}
    assert etats["npc_hevc"] == "non_pris_en_charge" and etats["correct"] == "correct"
    assert b.appliquer_version_regles(2) == 0                       # une seule fois


def test_ordre_a_traiter_d_abord(tmp_path):
    b = Base(tmp_path / "b.db")
    b.synchroniser({f"/f/{t}.mkv": (1, 1, t) for t in ("Alpha", "Bravo", "Charlie", "Delta")})
    with b.transaction() as c:
        c.execute("UPDATE films SET etat = 'correct'")
        c.execute("UPDATE films SET etat = 'a_verifier' WHERE titre = 'Charlie'")
        c.execute("UPDATE films SET etat = 'a_corriger' WHERE titre = 'Delta'")
    assert [r["titre"] for r in b.films()[0]] == ["Delta", "Charlie", "Alpha", "Bravo"]


# ---------------------------------------------------------------- Plex (faux serveur)

class Reponse(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def faux_plex(appels):
    def ouvrir(req, timeout=None):
        appels.append((req.full_url, dict(req.header_items())))
        if "/status/sessions" in req.full_url:
            corps = {"MediaContainer": {"Metadata": [{"Media": [{"Part": [{"file": "/films/A (2030)/A.mkv"}]}]}]}}
        elif req.full_url.endswith("/library/sections"):
            corps = {"MediaContainer": {"Directory": [{"key": "1", "Location": [{"path": "/films"}]},
                                                      {"key": "2", "Location": [{"path": "/films/Docs"}]}]}}
        else:
            corps = {}
        return Reponse(json.dumps(corps).encode())
    return ouvrir


def test_plex_lecture_et_actualisation_jeton_en_entete():
    appels = []
    p = Plex("http://plex.test:32400", "JETON-SECRET", ouvrir=faux_plex(appels))
    assert p.en_lecture("/films/A (2030)/A.mkv") and not p.en_lecture("/films/B (2030)/B.mkv")
    assert p.section_du_dossier("/films/Docs/X (2030)") == "2"
    assert p.actualiser("/films/B (2030)") == "1"
    assert all("JETON" not in url for url, _ in appels)
    assert all(h.get("X-plex-token") == "JETON-SECRET" for _, h in appels)
    assert any("refresh?path=%2Ffilms%2FB+%282030%29" in url for url, _ in appels)


def test_plex_non_regle_ou_injoignable():
    with pytest.raises(ErreurPlex):
        Plex("", "").fichiers_en_lecture()

    def panne(req, timeout=None):
        raise OSError("refusé")
    with pytest.raises(ErreurPlex) as e:
        Plex("http://plex.test", "J", ouvrir=panne).en_lecture("/x")
    assert "J" not in str(e.value).replace("Plex", "")
