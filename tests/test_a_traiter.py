"""Contrat 4 (socle 0.12.0) : les nombres « À traiter » de Projectionniste lus par l'Anneau (GET /api/maison/a-traiter).
Films et équipes inventés ; les nombres sont ceux de l'écran (GET /api/resume), jamais un second calcul."""
from __future__ import annotations

from app import main
from tests.aides import connecter

CLE = "cle-anneau-de-test-1234567890"
IDS = ["a-corriger", "echec-correction", "a-verifier", "echec-analyse", "langue-signale", "langue-equipes"]


def _lire(client):
    r = client.get("/api/maison/a-traiter", headers={"Authorization": f"Bearer {CLE}"})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    return r.json()


def _nombres(corps):
    return {t["id"]: t["nombre"] for t in corps["tuiles"]}


def test_acces_session_ou_cle_de_l_anneau_seulement(client, monkeypatch):
    assert client.get("/api/maison/a-traiter").status_code == 401
    monkeypatch.setenv("MAISON_JETON", "jeton-commun-de-test-12345")
    assert client.get("/api/maison/a-traiter", headers={"Authorization": "Bearer jeton-commun-de-test-12345"}).status_code == 401
    monkeypatch.setenv("ANNEAU_CLE", CLE)
    assert client.get("/api/maison/a-traiter", headers={"Authorization": f"Bearer {CLE}"}).status_code == 200
    assert client.get("/api/maison/a-traiter", headers={"Authorization": "Bearer mauvaise"}).status_code == 401
    connecter(client)
    assert client.get("/api/maison/a-traiter").status_code == 200          # la session de l'appli aussi
    assert client.post("/api/maison/a-traiter").status_code == 405


def test_tuiles_publiees_et_nombres_de_l_ecran(client, monkeypatch):
    monkeypatch.setenv("ANNEAU_CLE", CLE)
    base = main.ETAT["base"]
    client.post("/api/connexion", json={"mot_de_passe": "mot-de-passe-de-test"})
    client.post("/api/parcours")
    films = base.films(limite=10)[0]
    for f, etat in zip(films, ("a_corriger", "a_corriger", "echec")):
        base.marquer_film(f["id"], etat, ["Raison inventée."])
    for titre, action in (("Film inventé un", "ecarte"), ("Film inventé deux", "signale"), ("Film inventé trois", "echec")):
        cid = base.ouvrir_controle(1, titre, "Film.2030.MULTi.1080p.WEB.H265-EQUIPEINVENTEE", "EQUIPEINVENTEE", {})
        base.noter_controle(cid, action=action, message="Message inventé.", langue="vfq")
    main.A_TRAITER.oublier()
    corps = _lire(client)
    assert corps["contrat"] == 1 and corps["lien"] == "#/a-traiter"
    assert [t["id"] for t in corps["tuiles"]] == IDS
    assert all(t["lien"] == f"#/a-traiter?tuile={t['id']}" for t in corps["tuiles"])
    ecran = client.get("/api/resume").json()
    c, langue = ecran["compteurs"], ecran["langue"]
    attendu = {"a-corriger": c.get("a_corriger", 0), "echec-correction": c.get("echec_correction", 0),
               "a-verifier": c.get("a_verifier", 0), "echec-analyse": c.get("echec", 0),
               "langue-signale": langue["controles"].get("signale", 0) + langue["controles"].get("echec", 0),
               "langue-equipes": langue["equipes"]}
    assert _nombres(corps) == attendu
    assert attendu["a-corriger"] == 2 and attendu["echec-analyse"] == 1 and attendu["langue-signale"] == 2
    assert corps["total"] == sum(attendu.values())


def test_libelles_generiques(client, monkeypatch):
    monkeypatch.setenv("ANNEAU_CLE", CLE)
    noms = {t["id"]: t["nom"] for t in _lire(client)["tuiles"]}
    assert noms == {"a-corriger": "À corriger", "echec-correction": "Échecs de correction", "a-verifier": "À vérifier",
                    "echec-analyse": "Échecs d'analyse", "langue-signale": "À regarder",
                    "langue-equipes": "Équipes à exclure"}


def test_un_geste_change_le_nombre_a_la_lecture_suivante(client, monkeypatch):
    """POST /api/parcours remet les échecs d'analyse en file : le nombre lu juste après n'est plus celui d'avant."""
    monkeypatch.setenv("ANNEAU_CLE", CLE)
    base = main.ETAT["base"]
    connecter(client)
    client.post("/api/parcours")
    f = base.films(limite=1)[0][0]
    base.marquer_film(f["id"], "echec", ["Raison inventée."])
    main.A_TRAITER.oublier()
    assert _nombres(_lire(client))["echec-analyse"] == 1
    assert client.post("/api/parcours").status_code == 200                 # le geste : la lecture suivante est neuve
    assert _nombres(_lire(client))["echec-analyse"] == client.get("/api/resume").json()["compteurs"].get("echec", 0) == 0


def test_geste_refuse_ne_force_pas_le_calcul(client, monkeypatch):
    monkeypatch.setenv("ANNEAU_CLE", CLE)
    _lire(client)
    quand = main.A_TRAITER._quand
    assert client.post("/api/parcours").status_code == 401                 # sans session : refusé par la garde
    assert main.A_TRAITER._quand == quand
