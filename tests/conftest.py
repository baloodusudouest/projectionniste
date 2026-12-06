"""Fixtures communes : un dossier de films factices et l'appli de démonstration (sans tâches de fond)."""
import pytest

from app import main
from tests.aides import demarrer


@pytest.fixture()
def racine(tmp_path):
    r = tmp_path / "films"
    for nom in ("Film A (2030)", "Film B (2030)", "Autre C (2030)"):
        (r / nom).mkdir(parents=True)
        (r / nom / f"{nom}.mkv").write_bytes(b"x" * 10)
    return r


@pytest.fixture()
def client(tmp_path, racine):
    with demarrer(tmp_path, racine) as c:
        yield c
    main.ETAT.clear()
