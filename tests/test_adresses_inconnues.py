"""Socle 0.12.5 (audit du 12/12/2026) : une adresse de programme inconnue répond 404, jamais la page d'accueil."""
import pytest
from fastapi import HTTPException

from app import main


@pytest.mark.parametrize("chemin", ["api/nexiste-pas", "api", "api/a-traiter-v2/1", "ha/nexiste-pas", "externe/nexiste-pas"])
def test_adresse_de_programme_inconnue_repond_404(chemin):
    with pytest.raises(HTTPException) as e:
        main.interface(chemin)
    assert e.value.status_code == 404 and e.value.detail == "Adresse inconnue."


def test_route_d_interface_en_dernier():
    """La garde ne masque aucune vraie route : la route d'interface reste la dernière déclarée."""
    chemins = [getattr(r, "path", "") for r in main.app.routes]
    assert chemins[-1] == "/{chemin:path}"
