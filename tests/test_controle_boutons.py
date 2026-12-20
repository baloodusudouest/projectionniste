"""Le contrôle des boutons (tools/controle_boutons.py) échoue pour CHAQUE façon de dessiner un bouton à la main
(F8, revue d'Ultron) : <button en toute casse, svelte:element, role="button", type="button|submit|reset"."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("controle_boutons", RACINE / "tools" / "controle_boutons.py")
controle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(controle)


def arbre(tmp_path, fichiers: dict[str, str]) -> Path:
    for chemin, texte in fichiers.items():
        f = tmp_path / "frontend" / "src" / chemin
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(texte, encoding="utf-8")
    return tmp_path


def test_le_depot_est_propre():
    assert controle.controler(RACINE) == []


@pytest.mark.parametrize("balise", [
    "<button>x</button>",
    "<BUTTON>x</BUTTON>",
    "<Button >x</Button>".replace("Button", "bUtToN"),
    "< button>x</button>",
    "<svelte:element this=\"button\">x</svelte:element>",
    "<svelte:element this={'button'}>x</svelte:element>",
    "<div role=\"button\" tabindex=\"0\">x</div>",
    "<span ROLE='button'>x</span>",
    "<input type=\"submit\" value=\"x\">",
    "<input type=button value=x>",
    "<a href=\"#\" type=\"reset\">x</a>",
])
def test_chaque_facon_de_dessiner_un_bouton_echoue(tmp_path, balise):
    racine = arbre(tmp_path, {"pages/Exemple.svelte": f"<p>avant</p>\n{balise}\n"})
    problemes = controle.controler(racine)
    assert problemes and "pages/Exemple.svelte:2" in problemes[0]


def test_le_composant_bouton_et_ses_attributs_passent(tmp_path):
    racine = arbre(tmp_path, {"pages/Ok.svelte": "<Button type=\"submit\">Enregistrer</Button>\n<Button type=\"button\" variant=\"outline\">x</Button>\n"
                                                 "<!-- <button> cité en commentaire -->\n"})
    assert controle.controler(racine) == []


def test_les_composants_communs_ont_le_droit(tmp_path):
    racine = arbre(tmp_path, {"lib/components/BoutonMaintenu.svelte": "<button>x</button>\n",
                              "lib/components/ui/button/button.svelte": "<button>x</button>\n"})
    assert controle.controler(racine) == []


@pytest.mark.parametrize("classe", ["text-sm", "md:text-xs", "text-[0.95rem]", "text-2xl"])
def test_taille_au_jugee_echoue(tmp_path, classe):
    racine = arbre(tmp_path, {"pages/Taille.svelte": f"<p class=\"{classe}\">x</p>\n"})
    assert any("taille de texte" in p for p in controle.controler(racine))


def test_lib_services_n_est_plus_exempte(tmp_path):
    racine = arbre(tmp_path, {"lib/services/Services.svelte": "<button>x</button>\n<p class=\"text-sm\">y</p>\n"})
    assert len(controle.controler(racine)) == 2
