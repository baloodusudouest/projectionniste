"""Aides communes aux tests de l'API : démarrer l'appli avec une configuration de démonstration."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import main
from app.config import Config

MOT_DE_PASSE = "mot-de-passe-de-test"


def demarrer(tmp_path, racine=None, taches=False):
    main.ETAT.clear()
    main.A_TRAITER.oublier()                # contrat 4 : le calcul gardé d'un test d'avant ne sert pas
    main.SERVICES._dernier.clear()          # le registre est global au module : pas de résultat gardé d'un test à l'autre
    main.ETAT["cfg"] = Config(password=MOT_DE_PASSE, data=tmp_path / "donnees", static=tmp_path / "static",
                              attente_connexion=False, films_root=racine, taches_de_fond=taches)
    return TestClient(main.app)


def connecter(client):
    assert client.post("/api/connexion", json={"mot_de_passe": MOT_DE_PASSE}).status_code == 200
