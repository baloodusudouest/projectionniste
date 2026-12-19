"""Tests d'écran : Projectionniste ouvert dans un vrai navigateur, sur PC et iPhone, avec des films inventés.

À chaque écran : aucune erreur de page, aucun débordement horizontal. L'Anneau est un faux (aucun réseau), les
tâches de fond sont coupées, la liste est remplie à la main (aucun outil nécessaire). Sautés si Playwright ou
l'interface compilée manquent (la CI les installe : voir .github/workflows/tests.yml).
Le serveur est partagé entre les deux tailles : un test qui change un état le remet comme il l'a trouvé.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import threading
import time
import urllib.error
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
STATIQUE = Path(__file__).resolve().parents[1] / "app" / "static"
pytestmark = pytest.mark.skipif(not (STATIQUE / "index.html").exists(),
                                reason="interface non compilée (cd frontend && npx vite build)")

from app import __version__ as VERSION  # noqa: E402

MDP = "mot-de-passe-ecran"
TAILLES = {"pc": {"width": 1366, "height": 900}, "iphone": {"width": 390, "height": 844}}
GO = 1024 ** 3
ANNEAU = {"panne": False}

L5_RECADRE = {"active_area": {"presets": [{"id": 0, "left": 0, "right": 0, "top": 37, "bottom": 37},
                                           {"id": 1, "left": 0, "right": 0, "top": 0, "bottom": 0}],
                              "edits": {"0-99999": 0, "100000-143871": 1}}}
L5_VARIABLE = {"active_area": {"presets": [{"id": 0, "left": 0, "right": 0, "top": 0, "bottom": 276}],
                               "edits": {"0-199999": 0}}}
L5_SYMETRIQUE = {"active_area": {"presets": [{"id": 0, "left": 0, "right": 0, "top": 276, "bottom": 276}],
                                 "edits": {"0-199999": 0}}}
L5_ZERO = {"active_area": {"presets": [{"id": 0, "left": 0, "right": 0, "top": 0, "bottom": 0}], "edits": {"0-159999": 0}}}
# titre -> (état, largeur, hauteur, profil, compat, L5, taille en Go, raison)
DEMO = {
    "Film recadré (2030)": ("a_corriger", 3840, 1600, 8, 1, L5_RECADRE, 13, "Recadré (3840×1600) alors que la zone utile L5 n'est pas à zéro."),
    "Film à format variable (2030)": ("a_corriger", 3840, 2160, 8, 1, L5_VARIABLE, 26, "Zone utile L5 asymétrique sur au moins une plage."),
    "Film plein cadre à bandes (2030)": ("a_verifier", 3840, 2160, 8, 1, L5_SYMETRIQUE, 20, "Plein cadre avec une zone utile symétrique non nulle."),
    "Film propre un (2030)": ("correct", 3840, 2160, 8, 1, L5_ZERO, 18, "Zone utile L5 entièrement à zéro."),
    "Film propre deux (2030)": ("correct", 3840, 1600, 8, 1, L5_ZERO, 15, "Zone utile L5 entièrement à zéro."),
    "Film sans Dolby Vision (2030)": ("sans_dv", 1920, 1080, None, None, None, 5, "Pas de configuration Dolby Vision dans le fichier."),
    "Film ancien codec (2030)": ("non_pris_en_charge", 1280, 720, None, None, None, 2, "Codec mpeg4 : seul HEVC est pris en charge."),
    "Film illisible (2030)": ("echec", None, None, None, None, None, 1, "ffprobe a échoué (code 1) : Invalid data found when processing input"),
    "Film corrigé (2030)": ("corrige", 3840, 1600, 8, 1, L5_ZERO, 12, "Zone utile remise à zéro le 12/12/2030 en 40 min ; original dans la corbeille #recycle du dossier des films."),
    "Film profil sept (2030)": ("non_pris_en_charge", 3840, 2160, 7, 6, None, 40, "Dolby Vision profil 7 : seul le profil 8.1 est pris en charge."),
    "Film en cours (2030)": ("en_cours", None, None, None, None, None, 30, ""),
    "Film en attente (2030)": ("en_attente", None, None, None, None, None, 11, ""),
}
REMPLISSAGE = 110      # de quoi dépasser la première page de la liste (« Afficher plus »)
TOTAL = len(DEMO) + REMPLISSAGE


def faux_anneau(adresse, jeton):
    if ANNEAU["panne"]:
        raise urllib.error.URLError("refusé")
    if "?le=" not in adresse:
        return {"dates": ["2026-12-07", "2026-12-06"]}
    return {"le": adresse.split("?le=")[1], "version": "0.1.0", "reglages": {}}


@pytest.fixture(scope="module")
def adresse(tmp_path_factory):
    import httpx
    import uvicorn

    from app import main
    from app.config import Config
    from app.parcours import parcourir

    racine = tmp_path_factory.mktemp("salle")
    for titre in [*DEMO, *(f"Film de remplissage {i:03d} (2030)" for i in range(REMPLISSAGE))]:
        (racine / titre).mkdir()
        fichier = racine / titre / f"{titre} WEBDL.mkv"
        fichier.write_bytes(b"x")
        if titre in DEMO:
            os.truncate(fichier, DEMO[titre][6] * GO)          # fichier creux : la taille voulue sans l'espace disque
    main.ETAT.clear()
    main.SERVICES._dernier.clear()
    main.A_TRAITER.oublier()
    main.ETAT["cfg"] = Config(password=MDP, data=tmp_path_factory.mktemp("ecran"), static=STATIQUE, attente_connexion=False,
                              films_root=racine, taches_de_fond=False)
    main.ETAT["lire_anneau"] = faux_anneau
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    serveur = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=serveur.run, daemon=True).start()
    for _ in range(200):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    base = main.ETAT["base"]
    parcourir(base, racine)
    with base.transaction() as c:
        for titre, (etat, larg, haut, profil, compat, l5, go, raison) in DEMO.items():
            c.execute("UPDATE films SET etat = ?, largeur = ?, hauteur = ?, profil = ?, compat = ?, plages_l5 = ?, "
                      "images = ?, raisons = ? WHERE titre = ?",
                      (etat, larg, haut, profil, compat, json.dumps(l5) if l5 else None,
                       143872 if l5 else None, json.dumps([raison] if raison else [], ensure_ascii=False), titre))
        c.execute("UPDATE films SET etat = 'correct', largeur = 3840, hauteur = 2160, profil = 8, compat = 1, "
                  "raisons = '[\"Zone utile L5 entièrement à zéro.\"]' WHERE titre LIKE 'Film de remplissage%'")
    # 0.3.0 : langue — deux imports écartés de la même équipe (proposition d'exclusion), un signalé, un VFQ du stock
    for titre, action, message in (("Film québécois un (2030)", "ecarte", "Seulement du québécois : sortie en liste noire."),
                                   ("Film québécois deux (2030)", "ecarte", "Seulement du québécois : sortie en liste noire."),
                                   ("Film sans sortie connue (2030)", "signale", "Seulement du québécois, mais la sortie "
                                                                                 "téléchargée est introuvable (import manuel ?) : à voir à la main.")):
        cid = base.ouvrir_controle(1, titre, "Film.2030.MULTi.1080p.WEB.H265-EQUIPEDEMO", "EQUIPEDEMO", {})
        base.noter_controle(cid, action=action, message=message, langue="vfq")
    chemin = base._lire("SELECT chemin, taille, mtime_ns FROM films WHERE titre = 'Film propre un (2030)'")[0]
    base.enregistrer_langue(chemin["chemin"], chemin["taille"], chemin["mtime_ns"], "vfq", ["Seulement du québécois : 1 piste."])
    yield f"http://127.0.0.1:{port}"
    serveur.should_exit = True
    main.ETAT.clear()


@pytest.fixture(scope="module")
def navigateur():
    with pw.sync_playwright() as p:
        chrome = os.environ.get("CHROME") or shutil.which("google-chrome")
        b = p.chromium.launch(executable_path=chrome, args=["--no-sandbox"]) if chrome else p.chromium.launch()
        yield b
        b.close()


def ouvrir(navigateur, adresse, taille, page_hash="salle"):
    page = navigateur.new_page(viewport=TAILLES[taille])
    erreurs = []
    page.on("pageerror", lambda e: erreurs.append(str(e)))
    page.goto(adresse + "/#/" + page_hash)
    page.fill("#mot-de-passe", MDP)
    page.click("button[type=submit]")
    page.get_by_role("navigation", name="Sections").wait_for()          # connecté : l'écran du mot de passe a disparu
    page.get_by_role("heading", level=1).wait_for()
    return page, erreurs


def sans_debordement(page):
    assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")


@pytest.mark.parametrize("taille", TAILLES)
def test_salle_compteurs_film_en_cours_estimation_et_liste(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille)
    assert page.get_by_role("heading", level=1).inner_text() == "Salle"
    groupe = page.get_by_role("group", name="Films par état")
    groupe.get_by_role("button", name="À corriger : 2").wait_for()
    for nom in ("À vérifier : 1", "Corrigés : 1", f"DV correct : {2 + REMPLISSAGE}", "Sans DV : 1", "Non pris en charge : 2", "Échecs d'analyse : 1"):
        groupe.get_by_role("button", name=nom).wait_for()
    cours = page.get_by_role("region", name="Analyse en cours")
    cours.get_by_text("Film en cours (2030)").wait_for()
    assert "1 autre en attente" in cours.inner_text()
    estimation = page.get_by_role("region", name="Corrections")
    estimation.get_by_text("2 films à corriger, 39 Go").wait_for()        # 13 + 26 Go
    texte = estimation.inner_text().replace("\u202f", " ").replace("\u00a0", " ")
    assert "2 h 15" in texte                                              # 39 Go × 45/13 = 135 min
    assert "Vus au projecteur : 0 / 10" in texte and "Lecture seule" in texte   # démonstration en lecture seule
    liste = page.get_by_role("list", name="Films")
    liste.wait_for()
    assert liste.locator("li").count() == 100                             # première page
    page.get_by_text(f"100 sur {TOTAL} films").wait_for()
    page.get_by_role("button", name="Afficher plus").click()
    page.get_by_text(f"{TOTAL} sur {TOTAL} films").wait_for()
    sans_debordement(page)
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_salle_filtre_par_tuile_et_recherche_plages_lisibles(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille)
    groupe = page.get_by_role("group", name="Films par état")
    tuile = groupe.get_by_role("button", name="À corriger : 2")
    tuile.click()
    assert tuile.get_attribute("aria-pressed") == "true"
    liste = page.get_by_role("list", name="Films")
    page.get_by_text("2 sur 2 films").wait_for()
    texte = liste.inner_text().replace("\u202f", " ").replace("\u00a0", " ")       # espaces insécables des nombres
    assert "Film recadré (2030)" in texte and "Film à format variable (2030)" in texte and "propre" not in texte
    assert "3840×1600" in texte and "DV 8.1" in texte and "143 872 images" in texte and "13 Go" in texte
    assert "37/37 · 0/0" in texte and "0/276" in texte                    # plages L5 lisibles « haut/bas »
    assert "Recadré (3840×1600)" in texte and "asymétrique" in texte      # raison
    assert liste.get_by_text("À corriger", exact=True).count() == 2       # le libellé de l'état est écrit
    sans_debordement(page)
    tuile.click()                                                         # un second clic enlève le filtre
    assert tuile.get_attribute("aria-pressed") == "false"
    page.fill("#recherche", "plein cadre")
    page.get_by_text("1 sur 1 film", exact=True).wait_for()
    assert "Film plein cadre à bandes (2030)" in page.get_by_role("list", name="Films").inner_text()
    page.fill("#recherche", "introuvable-xyz")
    page.get_by_text("Aucun film ne correspond.").wait_for()
    page.fill("#recherche", "")
    page.select_option("#filtre-etat", "echec")
    page.get_by_text("Film illisible (2030)", exact=True).wait_for()
    assert "ffprobe a échoué" in page.get_by_role("list", name="Films").inner_text()
    sans_debordement(page)
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_a_traiter_tuiles_avec_nombre_et_listes(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille, "a-traiter")
    assert page.get_by_role("heading", level=1).inner_text() == "À traiter"
    groupe = page.get_by_role("group", name="Ce qui attend une décision")
    corriger = groupe.get_by_role("button", name="À corriger : 2")
    corriger.wait_for()
    assert corriger.get_attribute("aria-pressed") == "true"               # ouverte d'office : ce qui presse le plus
    page.get_by_role("list", name="Films").get_by_text("Film recadré (2030)", exact=True).wait_for()
    groupe.get_by_role("button", name="À vérifier : 1").click()
    page.get_by_role("list", name="Films").get_by_text("Film plein cadre à bandes (2030)", exact=True).wait_for()
    assert page.get_by_role("list", name="Films").locator("li").count() == 1
    groupe.get_by_role("button", name="Échecs d'analyse : 1").click()
    page.get_by_role("list", name="Films").get_by_text("Film illisible (2030)", exact=True).wait_for()
    # le compteur de l'onglet compte ce qui attend une décision : 2 + 1 + 1
    assert page.get_by_role("link", name="À traiter, 5 en attente de décision").count() == 1
    sans_debordement(page)
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_connexion_dossier_des_films(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille, "connexion")
    # 0.3.0 : quatre services (dossier, Plex, Radarr, Bazarr) : le composant commun passe en tuiles, on ouvre la fiche
    for nom in ("Radarr", "Bazarr"):
        page.get_by_role("button", name=nom).first.wait_for()
    page.get_by_role("button", name="Dossier des films").first.click()
    page.get_by_role("heading", name="Dossier des films").wait_for()
    carte = page.locator("article", has=page.get_by_role("heading", name="Dossier des films"))
    assert "bouton" in carte.inner_text() and "corbeille" in carte.inner_text()
    carte.get_by_role("button", name="Vérifier").click()
    carte.get_by_text("Répond", exact=True).wait_for()
    carte.get_by_text(f"Lisible, {TOTAL} fichiers vus.").wait_for()   # le voyant et le nombre de fichiers vus
    assert carte.get_by_role("button", name="Synchroniser").count() == 0                # aucun geste qui écrit
    sans_debordement(page)
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_reglages_versions_lecture_seule_parcours_et_restauration(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille, "reglages")
    assert page.get_by_role("heading", level=1).inner_text() == "Réglages"
    outils = page.get_by_role("region", name="Outils")
    outils.get_by_text("dovi_tool", exact=True).wait_for()
    assert "ffmpeg (ffprobe)" in outils.inner_text() and "mkvmerge" in outils.inner_text()
    page.get_by_role("region", name="Écriture").get_by_text("Lecture seule", exact=True).wait_for()
    assert "aucune correction" in page.get_by_role("region", name="Écriture").inner_text()
    page.get_by_role("region", name="Journal des corrections").get_by_text("Aucune correction pour l'instant.").wait_for()
    page.get_by_text(f"Projectionniste {VERSION}").wait_for()
    parcours = page.get_by_role("region", name="Parcours")
    parcours.get_by_role("button", name="Relancer le parcours").click()
    # « Relancer » remet aussi en file les échecs d'analyse (ici : 1) ; le serveur est partagé, on remet l'état d'avant
    parcours.get_by_text(f"Parcours terminé : {TOTAL} fichiers vus, 0 nouveau, 0 modifié, 0 retiré, 1 échec remis en file.").wait_for()
    from app import main
    with main.ETAT["base"].transaction() as c:
        c.execute("UPDATE films SET etat = 'echec' WHERE titre = 'Film illisible (2030)'")
    # 0.5.0 : premier réglage d'usage (correction automatique), le bloc « Restaurer » apparaît
    page.get_by_role("region", name="Restaurer les réglages").wait_for()
    sans_debordement(page)
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_corriger_refuse_en_lecture_seule_et_vu_au_projecteur(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille, "a-traiter")
    liste = page.get_by_role("list", name="Films")
    film = liste.locator("li", has=page.get_by_text("Film recadré (2030)", exact=True))
    film.get_by_role("button", name="Corriger…").click()
    refus = film.get_by_role("list", name="Correction impossible")
    refus.wait_for()
    assert "Lecture seule" in refus.inner_text()
    assert film.get_by_role("button", name="Corriger maintenant").count() == 0
    film.get_by_role("button", name="Fermer").click()
    sans_debordement(page)
    page.goto(adresse + "/#/salle")
    page.get_by_role("group", name="Films par état").get_by_role("button", name="Corrigés : 1").click()
    corrige = page.get_by_role("list", name="Films").locator("li", has=page.get_by_text("Film corrigé (2030)", exact=True))
    corrige.get_by_role("button", name="Vu au projecteur").wait_for()
    assert "corbeille #recycle" in corrige.inner_text()
    sans_debordement(page)
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_navigation_quatre_entrees_dans_le_meme_ordre(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille)
    liens = page.get_by_role("navigation", name="Sections").get_by_role("link")
    assert liens.count() == 4
    noms = [liens.nth(i).get_attribute("aria-label") for i in range(4)]
    assert noms[0] == "Salle" and noms[1].startswith("À traiter") and noms[2:] == ["Connexion", "Réglages"]
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(21, 19, 17)"        # toujours sombre
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_a_traiter_langue(navigateur, adresse, taille):
    """0.3.0 : tuiles de langue, liste des imports écartés, stock, équipe proposée (bouton coupé en lecture seule)."""
    page, erreurs = ouvrir(navigateur, adresse, taille, "a-traiter")
    groupe = page.get_by_role("group", name="Langue : ce qui attend")
    groupe.get_by_role("button", name="VFQ écartés : 2").wait_for()
    for nom in ("À regarder : 1", "VFQ dans le stock : 1", "Équipes à exclure : 1"):
        groupe.get_by_role("button", name=nom).wait_for()
    page.get_by_role("list", name="Contrôles d'import").get_by_text("Film québécois deux (2030)").wait_for()
    groupe.get_by_role("button", name="VFQ dans le stock : 1").click()
    page.get_by_role("list", name="Films du stock en VFQ").get_by_text("Film propre un (2030)", exact=True).wait_for()
    groupe.get_by_role("button", name="Équipes à exclure : 1").click()
    equipes = page.get_by_role("list", name="Équipes proposées")
    equipes.get_by_text("EQUIPEDEMO").wait_for()
    assert equipes.get_by_role("button", name="Exclure dans Radarr").is_disabled()       # démonstration en lecture seule
    groupe.get_by_role("button", name="À regarder : 1").click()
    page.get_by_text("import manuel").wait_for()
    sans_debordement(page)
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
@pytest.mark.parametrize("tuile,etat", [("a-corriger", "À corriger"), ("echec-analyse", "Échecs d'analyse"),
                                        ("langue-equipes", "Équipes à exclure")])
def test_a_traiter_ouvert_sur_une_tuile_par_l_anneau(navigateur, adresse, taille, tuile, etat):
    """Contrat 4 : « #/a-traiter?tuile=<id> » ouvre l'écran « À traiter », l'élément #<id> existe et sa liste est ouverte."""
    page, erreurs = ouvrir(navigateur, adresse, taille, "a-traiter?tuile=" + tuile)
    assert page.get_by_role("heading", level=1).inner_text() == "À traiter"
    page.locator("#" + tuile).wait_for()
    assert page.locator("#" + tuile).get_attribute("aria-pressed") == "true"
    assert etat in page.locator("#" + tuile).inner_text()
    sans_debordement(page)
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_file_de_corrections_visible_retirer_et_ajouter(navigateur, adresse, taille):
    """0.5.0 : la file sous les corrections (titre, « auto », Retirer), pause et sa raison ; « Ajouter à la file » sur la
    fiche quand la file n'est pas vide. La démonstration est en lecture seule : la file est en pause."""
    from app import main
    base = main.ETAT["base"]
    variable = base._lire("SELECT * FROM films WHERE titre = 'Film à format variable (2030)'")[0]
    base.file_ajouter(variable, "auto")
    try:
        page, erreurs = ouvrir(navigateur, adresse, taille)
        corrections = page.get_by_role("region", name="Corrections")
        corrections.get_by_text("File en pause : Lecture seule", exact=False).wait_for()
        file = corrections.get_by_role("list", name="File de corrections")
        file.get_by_text("Film à format variable (2030)").wait_for()
        assert "auto" in file.inner_text() and "1." in file.inner_text()
        retirer = file.get_by_role("button", name="Retirer Film à format variable (2030) de la file")
        assert retirer.bounding_box()["height"] >= 44
        sans_debordement(page)
        # la fiche : film en file (position, Retirer), autre film « Ajouter à la file » (refusé : lecture seule)
        page.get_by_role("group", name="Films par état").get_by_role("button", name="À corriger : 2").click()
        liste = page.get_by_role("list", name="Films")
        dans_file = liste.locator("li", has=page.get_by_text("Film à format variable (2030)", exact=True))
        dans_file.get_by_text("En file, position 1.").wait_for()
        dans_file.get_by_role("button", name="Retirer de la file").wait_for()
        autre = liste.locator("li", has=page.get_by_text("Film recadré (2030)", exact=True))
        autre.get_by_role("button", name="Ajouter à la file").click()
        autre.get_by_text("Lecture seule", exact=False).wait_for()
        sans_debordement(page)
        retirer.click()
        corrections.get_by_text("« Film à format variable (2030) » retiré de la file.").wait_for()
        file.wait_for(state="detached")
        assert corrections.get_by_text("File en pause", exact=False).count() == 0
        sans_debordement(page)
        assert erreurs == []
        page.close()
    finally:
        base.file_retirer(variable["id"])


@pytest.mark.parametrize("taille", TAILLES)
def test_reglages_interrupteur_correction_automatique(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille, "reglages")
    bloc = page.get_by_role("region", name="Réglages", exact=True)
    interrupteur = bloc.get_by_role("switch", name="Corriger automatiquement les films trouvés")
    interrupteur.wait_for()
    assert interrupteur.get_attribute("aria-checked") == "false"            # éteint par défaut
    assert interrupteur.bounding_box()["height"] >= 44
    enregistrer = bloc.get_by_role("button", name="Enregistrer")
    assert enregistrer.is_disabled()                                        # rien n'a changé
    interrupteur.click()
    assert interrupteur.get_attribute("aria-checked") == "true"
    enregistrer.click()
    bloc.get_by_text("Réglages enregistrés.").wait_for()
    from app import main
    assert main.ETAT["reglages"].get("corriger_auto") is True
    sans_debordement(page)
    interrupteur.click()                                                    # serveur partagé : on remet l'état d'avant
    enregistrer.click()
    for _ in range(100):
        if main.ETAT["reglages"].get("corriger_auto") is False:
            break
        time.sleep(0.05)
    assert main.ETAT["reglages"].get("corriger_auto") is False
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_file_de_plus_de_cinq_films_repliee_puis_ouverte(navigateur, adresse, taille):
    """Socle 0.15.0 : la file de corrections de plus de 5 films part repliée (nombre visible) et s'ouvre au clic."""
    from app import main
    base = main.ETAT["base"]
    films = base._lire("SELECT * FROM films WHERE titre LIKE 'Film de remplissage%' ORDER BY id LIMIT 6")
    assert len(films) == 6
    for f in films:
        base.file_ajouter(f, "auto")
    try:
        page, erreurs = ouvrir(navigateur, adresse, taille)
        corrections = page.get_by_role("region", name="Corrections")
        en_tete = corrections.locator("details[data-repliable] > summary", has_text="File d'attente")
        en_tete.wait_for()
        bloc = en_tete.locator("xpath=..")
        assert en_tete.locator("span.tabular-nums").inner_text() == "6"
        assert bloc.get_attribute("open") is None                 # plus de 5 : repliée au départ
        assert not corrections.locator("ol[aria-label='File de corrections']").is_visible()
        en_tete.click()
        file = corrections.get_by_role("list", name="File de corrections")
        file.wait_for()
        assert file.locator("> li").count() == 6
        sans_debordement(page)
        assert erreurs == []
        page.close()
    finally:
        for f in films:
            base.file_retirer(f["id"])
