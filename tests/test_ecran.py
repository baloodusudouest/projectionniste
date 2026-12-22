"""Tests d'écran (0.7.0) : Projectionniste ouvert dans un vrai navigateur, sur PC et iPhone, avec des films inventés.

À chaque écran : aucune erreur de page ni de console, aucun débordement horizontal. L'Anneau est un faux (aucun réseau),
les tâches de fond sont coupées, la liste est remplie à la main (aucun outil nécessaire). Le serveur est le vrai :
les routes de la fiche, du verdict, des gestes d'échec, du journal et du changelog ne sont pas simulées.
0.7.0 (charte 0.17.0, pilote) : ordre du menu, rail (icône, nom, version, changelog), Salle sans grandes tuiles, « Titre
(année) » seul dans les listes, fiche du film, verdict puis « Annuler » dans le Journal, gestes d'un échec dans l'ordre de
sa cause, « Retélécharger » refusé en lecture seule, contraste de --app-texte.
Sautés si Playwright ou l'interface compilée manquent (la CI les installe : voir .github/workflows/tests.yml).
Le serveur est partagé entre les deux tailles : un test qui change un état le remet comme il l'a trouvé.
"""
from __future__ import annotations

import json
import os
import re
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
ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
IMDB = re.compile(r"\btt\d{5,}\b")

L5_RECADRE = {"active_area": {"presets": [{"id": 0, "left": 0, "right": 0, "top": 37, "bottom": 37},
                                           {"id": 1, "left": 0, "right": 0, "top": 0, "bottom": 0}],
                              "edits": {"0-99999": 0, "100000-143871": 1}}}
L5_VARIABLE = {"active_area": {"presets": [{"id": 0, "left": 0, "right": 0, "top": 0, "bottom": 276}],
                               "edits": {"0-199999": 0}}}
L5_SYMETRIQUE = {"active_area": {"presets": [{"id": 0, "left": 0, "right": 0, "top": 276, "bottom": 276}],
                                 "edits": {"0-199999": 0}}}
L5_ZERO = {"active_area": {"presets": [{"id": 0, "left": 0, "right": 0, "top": 0, "bottom": 0}], "edits": {"0-159999": 0}}}
DELAI = "ErreurOutil: dovi_tool n'a pas fini en 30 min : arrêté."
FLUX = "ErreurOutil: dovi_tool : Error: Invalid PPS index"
# titre du dossier -> (état, largeur, hauteur, profil, compat, L5, taille en Go, raison)
DEMO = {
    "Film recadré (2030)": ("a_corriger", 3840, 1600, 8, 1, L5_RECADRE, 13, "Recadré (3840×1600) alors que la zone utile L5 n'est pas à zéro."),
    "Film à format variable (2030)": ("a_corriger", 3840, 2160, 8, 1, L5_VARIABLE, 26, "Zone utile L5 asymétrique sur au moins une plage."),
    "Film plein cadre à bandes (2030)": ("a_verifier", 3840, 2160, 8, 1, L5_SYMETRIQUE, 20, "Plein cadre avec une zone utile symétrique non nulle."),
    "Film à vérifier huit six (2030) (tt7654321)": ("a_verifier", 3840, 2160, 8, 6, L5_ZERO, 21, "Dolby Vision profil 8.6 : la mesure des bandes n'est faite que pour le 8.1."),
    "Film propre un (2030)": ("correct", 3840, 2160, 8, 1, L5_ZERO, 18, "Zone utile L5 entièrement à zéro."),
    "Film propre deux (2030)": ("correct", 3840, 1600, 8, 1, L5_ZERO, 15, "Zone utile L5 entièrement à zéro."),
    "Film sans Dolby Vision (2030)": ("sans_dv", 1920, 1080, None, None, None, 5, "Pas de configuration Dolby Vision dans le fichier."),
    "Film ancien codec (2030)": ("non_pris_en_charge", 1280, 720, None, None, None, 2, "Codec mpeg4 : seul HEVC est pris en charge."),
    "Film illisible (2030)": ("echec", None, None, None, None, None, 1, "ffprobe a échoué (code 1) : Invalid data found when processing input"),
    "Film trop long (2030)": ("echec", None, None, None, None, None, 1, DELAI),
    "Film flux abîmé (2030)": ("echec", None, None, None, None, None, 1, FLUX),
    "Film ignoré (2030)": ("echec", None, None, None, None, None, 1, DELAI),
    "Film corrigé (2030)": ("corrige", 3840, 1600, 8, 1, L5_ZERO, 12, "Zone utile remise à zéro le 12/12/2030 en 40 min ; original dans la corbeille #recycle du dossier des films."),
    "Film profil sept (2030)": ("non_pris_en_charge", 3840, 2160, 7, 6, None, 40, "Dolby Vision profil 7 : seul le profil 8.1 est pris en charge."),
    "Film en cours (2030)": ("en_cours", None, None, None, None, None, 30, ""),
    "Film en attente (2030)": ("en_attente", None, None, None, None, None, 11, ""),
}
REMPLISSAGE = 110      # de quoi dépasser la première page de la liste (« Afficher plus »)
TOTAL = len(DEMO) + REMPLISSAGE
# Ce qui attend une décision, sans le film ignoré : 2 à corriger, 2 à vérifier, 3 échecs d'analyse, 1 à regarder (langue), 1 équipe
A_TRAITER = 2 + 2 + 3 + 1 + 1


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
        c.execute("UPDATE films SET ignore = 1 WHERE titre = 'Film ignoré (2030)'")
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
    main.A_TRAITER.oublier()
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
    """Ouvre un écran connecté. `erreurs` reçoit les plantages de la page et les erreurs de la console.
    iPhone : écran tactile (pas de survol, « Supprimer » en deux temps)."""
    contexte = {"has_touch": True, "is_mobile": True} if taille == "iphone" else {}
    ctx = navigateur.new_context(viewport=TAILLES[taille], **contexte)
    page = ctx.new_page()
    page.set_default_timeout(6000)
    erreurs = []
    page.on("pageerror", lambda e: erreurs.append(f"exception : {e}"))
    page.on("console", lambda m: erreurs.append(f"console : {m.text}") if m.type == "error" else None)
    page.goto(adresse + "/#/" + page_hash)
    page.fill("#mot-de-passe", MDP)
    page.click("button[type=submit]")
    page.locator("nav[aria-label=Sections]").wait_for()                 # connecté : l'écran du mot de passe a disparu
    page.get_by_role("main").get_by_role("heading", level=1).wait_for()
    return page, erreurs


def sans_debordement(page):
    assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")


def texte(loc):
    return loc.inner_text().replace("\u202f", " ").replace("\u00a0", " ")


def film_id(titre):
    from app import main
    return main.ETAT["base"]._lire("SELECT id FROM films WHERE titre = ?", (titre,))[0]["id"]


def remettre(titre, **champs):
    """Remet un film dans l'état d'avant un test (serveur partagé) : colonnes de la table films."""
    from app import main
    with main.ETAT["base"].transaction() as c:
        for cle, valeur in champs.items():
            c.execute(f"UPDATE films SET {cle} = ? WHERE titre = ?", (valeur, titre))
    main.A_TRAITER.oublier()


def restaurer_film(titre):
    """Remet un film de démonstration comme à la fabrication (état, raisons, verdict, ignoré), quoi qu'un test ait fait."""
    from app import main
    etat, _l, _h, _p, _c, _l5, _g, raison = DEMO[titre]
    with main.ETAT["base"].transaction() as c:
        c.execute("UPDATE films SET etat = ?, raisons = ?, verdict = NULL, verdict_le = NULL, ignore = ?, delai_x = 1 WHERE titre = ?",
                  (etat, json.dumps([raison] if raison else [], ensure_ascii=False), 1 if titre == "Film ignoré (2030)" else 0, titre))
    main.A_TRAITER.oublier()


def ligne(page, titre_affiche):
    """La ligne d'un film dans la liste ouverte, retrouvée par son titre affiché."""
    return page.get_by_role("list", name="Films").locator("li", has=page.get_by_role("link", name=titre_affiche))


def maintenir(page, bouton, taille):
    """Confirme un geste qui retire : appui maintenu 1,5 s sur PC, « Supprimer » puis « Valider » au toucher."""
    if taille == "pc":
        bouton.hover()
        page.mouse.down()
        page.wait_for_timeout(1800)
        page.mouse.up()
    else:
        bouton.tap()
        page.wait_for_timeout(700)                                      # le « Valider » ignore les 600 premières ms
        page.get_by_role("button", name=re.compile("^Valider")).first.tap()


def ouvrir_journal(page):
    """Le Journal du bloc Réglages : sa liste, dépliée si elle a plus de 5 lignes."""
    journal = page.get_by_role("region", name="Journal")
    journal.get_by_role("heading", name="Journal").wait_for()
    resume = journal.locator("details[data-repliable]:not([open]) > summary")
    if resume.count():
        resume.first.click()
    return journal


def gestes_de(ligne_film):
    """Les noms des gestes d'une ligne, dans l'ordre : les icônes, puis ce qui est dans le menu « ⋯ »."""
    groupe = ligne_film.get_by_role("group", name="Gestes sur ce film")
    noms = [b.get_attribute("aria-label") for b in groupe.locator("button[aria-label]").all()
            if b.get_attribute("aria-label") != "Plus d'actions"]
    plus = groupe.get_by_role("button", name="Plus d'actions")
    if plus.count():
        plus.click()
        noms += [m.inner_text().strip() for m in groupe.get_by_role("menuitem").all()]
        ligne_film.page.keyboard.press("Escape")
    return noms


# ------------------------------------------------------------------ menu, rail, ouverture

@pytest.mark.parametrize("taille", TAILLES)
def test_ordre_du_menu_rail_et_changelog(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille)
    entrees = page.locator("nav[aria-label=Sections] > a")
    assert [e.get_attribute("aria-label") for e in entrees.all()] == [f"À traiter, {A_TRAITER}", "Salle", "Connexion", "Réglages"]
    assert page.locator("nav[aria-label=Sections] > a[aria-current=page]").get_attribute("aria-label") == "Salle"
    assert page.get_by_role("main").locator("header p.etiquette").count() == 0             # aucun surtitre
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(21, 19, 17)"        # toujours sombre
    rail = page.get_by_role("navigation", name="Sections")
    if taille == "pc":
        assert rail.locator("img[src='/icone.svg']").is_visible()            # l'icône de l'appli, puis son nom
        assert rail.get_by_text("Projectionniste", exact=True).first.is_visible()
        assert texte(rail.locator("[data-version]")).strip() == f"Projectionniste {VERSION}"
        rail.locator("[data-version]").click()
        dialogue = page.get_by_role("dialog")
        dialogue.get_by_role("heading", name=re.compile("^Nouveautés")).wait_for()
        dialogue.get_by_text(VERSION).first.wait_for()                         # le changelog se lit après l'ouverture
        page.keyboard.press("Escape")
        dialogue.wait_for(state="detached")
        assert page.evaluate("document.activeElement.hasAttribute('data-version')")        # le focus revient sur la version
    else:
        assert not rail.locator("img").is_visible()
        page.goto(adresse + "/#/reglages")
        page.get_by_role("button", name=f"Nouveautés de la version {VERSION}").click()
        page.get_by_role("dialog").get_by_role("heading", name=re.compile("^Nouveautés")).wait_for()
    sans_debordement(page)
    assert erreurs == []
    page.close()


def test_ouverture_sur_la_salle_et_adresses_precises(navigateur, adresse):
    page, erreurs = ouvrir(navigateur, adresse, "pc", "")                    # adresse vide : l'écran principal, la Salle
    assert page.get_by_role("main").get_by_role("heading", level=1).inner_text() == "Salle"
    page.goto(adresse + "/#/reglages")
    assert page.get_by_role("main").get_by_role("heading", level=1).inner_text() == "Réglages"   # adresse précise : cet écran
    page.goto(adresse + "/#/a-traiter?tuile=echec-analyse")                  # contrat 4 : l'Anneau ouvre À traiter sur la tuile
    assert page.get_by_role("main").get_by_role("heading", level=1).inner_text() == "À traiter"
    assert erreurs == []
    page.close()


# ------------------------------------------------------------------ Salle

@pytest.mark.parametrize("taille", TAILLES)
def test_salle_sans_grandes_tuiles_stock_en_petit_et_listes_titre_annee(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille)
    assert page.get_by_role("heading", level=1).inner_text() == "Salle"
    stock = page.locator("[data-stock]")
    stock.wait_for()
    # une ligne discrète : le total, puis le stock qui n'attend rien ; ce qui attend une décision n'y est plus
    ligne_stock = " ".join(texte(stock).split())
    assert ligne_stock.startswith(f"{TOTAL} films :")
    for libelle in (f"{2 + REMPLISSAGE} DV correct", "1 sans DV", "1 corrigé", "2 non pris en charge"):
        assert libelle in ligne_stock
    assert "à vérifier" not in ligne_stock.lower() and "échec" not in ligne_stock.lower()
    assert page.get_by_role("group", name="Films par état").count() == 0                 # plus aucune grande tuile
    assert page.locator(".chiffre").count() == 0
    cours = page.get_by_role("region", name="Analyse en cours")
    cours.get_by_text("Film en cours").wait_for()
    assert "1 autre en attente" in cours.inner_text()
    corrections = page.get_by_role("region", name="Corrections")
    corrections.get_by_text("2 films à corriger, 39 Go").wait_for()                       # 13 + 26 Go
    assert "2 h 15" in texte(corrections)                                                 # 39 Go × 45/13 = 135 min
    assert "Films corrigés vérifiés au projecteur : 0 sur 10. À 10, la correction en continu (palier 3) pourra être essayée." in texte(corrections)
    assert "Obsolète" not in texte(corrections) and "condition du passage" not in texte(corrections)
    # la liste : « Titre (année) » seul, jamais l'identifiant IMDb ni le nom du fichier
    liste = page.get_by_role("list", name="Films")
    liste.wait_for()
    assert liste.locator("li").count() == 100                                            # première page
    corps = texte(liste)
    assert "Film recadré (2030)" in corps
    assert not IMDB.search(corps) and "WEBDL" not in corps and ".mkv" not in corps
    assert "tt7654321" not in corps
    page.select_option("#filtre-etat", "a_verifier")
    liste.locator("li").nth(1).wait_for()
    assert "Film à vérifier huit six (2030)" in texte(liste) and "tt7654321" not in texte(liste)
    page.select_option("#filtre-etat", "")
    page.get_by_text(f"100 sur {TOTAL} films").wait_for()
    page.get_by_role("button", name="Afficher plus").click()
    page.get_by_text(f"{TOTAL} sur {TOTAL} films").wait_for()
    sans_debordement(page)
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_salle_chaque_nombre_du_stock_filtre_la_liste_et_la_recherche(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille)
    stock = page.locator("[data-stock]")
    stock.wait_for()
    bouton = stock.get_by_role("button", name="sans DV : 1")
    bouton.click()
    assert bouton.get_attribute("aria-pressed") == "true"
    liste = page.get_by_role("list", name="Films")
    page.get_by_text("1 sur 1 film", exact=True).wait_for()
    assert "Film sans Dolby Vision (2030)" in texte(liste)
    bouton.click()                                                                       # un second clic enlève le filtre
    assert bouton.get_attribute("aria-pressed") == "false"
    page.fill("#recherche", "plein cadre")
    page.get_by_text("1 sur 1 film", exact=True).wait_for()
    assert "Film plein cadre à bandes (2030)" in texte(page.get_by_role("list", name="Films"))
    page.fill("#recherche", "introuvable-xyz")
    page.get_by_text("Aucun film ne correspond.").wait_for()
    page.fill("#recherche", "")
    # l'ignoré reste dans la liste de la Salle, avec sa mention
    page.select_option("#filtre-etat", "echec")
    ignore = ligne(page, "Film ignoré (2030)")
    ignore.wait_for()
    assert "Ignoré" in texte(ignore)
    sans_debordement(page)
    assert erreurs == []
    page.close()


# ------------------------------------------------------------------ À traiter

@pytest.mark.parametrize("taille", TAILLES)
def test_a_traiter_tuiles_a_nombre_sans_les_zeros_ni_les_ignores(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille, "a-traiter")
    assert page.get_by_role("heading", level=1).inner_text() == "À traiter"
    groupe = page.get_by_role("group", name="Ce qui attend une décision")
    groupe.get_by_role("button", name="À corriger : 2").wait_for()
    noms = [b.get_attribute("aria-label") for b in groupe.get_by_role("button").all()]
    assert noms[:4] == ["À corriger : 2", "À vérifier : 2", "Échecs d'analyse : 3", "À regarder : 1"]     # le film ignoré ne compte pas
    assert "Équipes à exclure : 1" in noms
    assert not any(n.startswith("Échecs de correction") for n in noms)                   # une tuile à 0 n'est pas montrée
    assert not any(n.startswith("Données") for n in noms)                                # ni « Données » : le dossier est inscriptible
    assert groupe.get_by_role("button", name="À corriger : 2").get_attribute("aria-pressed") == "true"   # la première est ouverte
    ligne(page, "Film recadré (2030)").wait_for()
    # état actif : fond plus clair et filet fin de la couleur de l'appli, jamais un fond plein ni un liseré rouge
    actif = groupe.get_by_role("button", name="À corriger : 2")
    assert actif.evaluate("e => getComputedStyle(e).borderTopWidth") == "1px"
    fond = actif.evaluate("e => getComputedStyle(e).backgroundColor")
    assert fond != "rgb(112, 93, 200)"
    groupe.get_by_role("button", name="Échecs d'analyse : 3").click()
    page.get_by_role("list", name="Films").locator("li").nth(2).wait_for()
    assert page.get_by_role("list", name="Films").locator("li").count() == 3
    assert ligne(page, "Film ignoré (2030)").count() == 0
    # les nombres des tuiles et celui du rail sont les mêmes que ceux de l'Anneau
    assert page.get_by_role("link", name=f"À traiter, {A_TRAITER}").count() == 1
    sans_debordement(page)
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_a_traiter_langue_en_tuiles_et_listes(navigateur, adresse, taille):
    """0.3.0 : la langue est dans le même rang de tuiles ; les imports écartés et le stock VFQ ne sont que pour information."""
    page, erreurs = ouvrir(navigateur, adresse, taille, "a-traiter")
    groupe = page.get_by_role("group", name="Ce qui attend une décision")
    info = page.get_by_role("region", name="Pour information")
    info.get_by_role("button", name="VFQ écartés : 2").wait_for()
    for nom in ("À regarder : 1", "Équipes à exclure : 1"):
        groupe.get_by_role("button", name=nom).wait_for()
    info.get_by_role("button", name="VFQ dans le stock : 1").wait_for()
    info.get_by_role("button", name="VFQ écartés : 2").click()
    page.get_by_role("list", name="Contrôles d'import").get_by_text("Film québécois deux (2030)").wait_for()
    info.get_by_role("button", name="VFQ dans le stock : 1").click()
    page.get_by_role("list", name="Films du stock en VFQ").get_by_role("link", name="Film propre un (2030)", exact=True).wait_for()
    groupe.get_by_role("button", name="Équipes à exclure : 1").click()
    equipes = page.get_by_role("list", name="Équipes proposées")
    equipes.get_by_text("EQUIPEDEMO").wait_for()
    assert equipes.get_by_role("button", name="Exclure dans Radarr").is_disabled()       # démonstration en lecture seule
    assert not ISO.search(texte(equipes))                                               # « dernière 20 déc. 2026 », jamais AAAA-MM-JJ
    groupe.get_by_role("button", name="À regarder : 1").click()
    page.get_by_text("import manuel").wait_for()
    sans_debordement(page)
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
@pytest.mark.parametrize("tuile,nom", [("a-corriger", "À corriger"), ("echec-analyse", "Échecs d'analyse"),
                                       ("langue-equipes", "Équipes à exclure")])
def test_a_traiter_ouvert_sur_une_tuile_par_l_anneau(navigateur, adresse, taille, tuile, nom):
    """Contrat 4 : « #/a-traiter?tuile=<id> » ouvre l'écran « À traiter », l'élément #<id> existe et sa liste est ouverte."""
    page, erreurs = ouvrir(navigateur, adresse, taille, "a-traiter?tuile=" + tuile)
    assert page.get_by_role("heading", level=1).inner_text() == "À traiter"
    page.locator("#" + tuile).wait_for()
    assert page.locator("#" + tuile).get_attribute("aria-pressed") == "true"
    assert nom.lower() in page.locator("#" + tuile).inner_text().lower()          # l'étiquette est en capitales (CSS)
    sans_debordement(page)
    assert erreurs == []
    page.close()


def test_a_traiter_tuile_passee_a_zero_dit_plus_rien_ici(navigateur, adresse):
    page, erreurs = ouvrir(navigateur, adresse, "pc", "a-traiter?tuile=echec-correction")
    page.get_by_text("Plus rien ici.").wait_for()
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_corriger_refuse_en_lecture_seule_et_vu_au_projecteur(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille, "a-traiter")
    film = ligne(page, "Film recadré (2030)")
    film.get_by_role("button", name=re.compile("^Corriger")).click()
    refus = film.get_by_role("list", name="Correction impossible")
    refus.wait_for()
    assert "Lecture seule" in refus.inner_text()
    assert film.get_by_role("button", name="Corriger maintenant").count() == 0
    film.get_by_role("button", name="Fermer").click()
    sans_debordement(page)
    # « Vu au projecteur » est dans la fiche du film corrigé
    page.goto(adresse + f"/#/film/{film_id('Film corrigé (2030)')}")
    fiche = page.get_by_role("dialog")
    fiche.get_by_role("button", name="Vu au projecteur").wait_for()
    assert "corbeille" in texte(fiche)
    sans_debordement(page)
    assert erreurs == []
    page.close()


# ------------------------------------------------------------------ fiche du film

@pytest.mark.parametrize("taille", TAILLES)
def test_fiche_ouverte_depuis_a_traiter_consigne_mesures_et_retour(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille, "a-traiter")
    groupe = page.get_by_role("group", name="Ce qui attend une décision")
    groupe.get_by_role("button", name="À vérifier : 2").click()
    page.get_by_role("link", name="Film à vérifier huit six (2030)", exact=True).click()
    fiche = page.get_by_role("dialog")
    fiche.get_by_role("heading", name=re.compile("^Film à vérifier huit six")).wait_for()
    assert page.evaluate("location.hash") == f"#/film/{film_id('Film à vérifier huit six (2030) (tt7654321)')}"
    corps = texte(fiche)
    assert "IMDb tt7654321" in corps                                                      # l'identifiant n'est que dans la fiche
    assert "À vérifier" in corps and "Film à vérifier huit six (2030) (tt7654321) WEBDL.mkv" in corps    # le nom du fichier aussi
    assert "Lance le film au Valerion en Dolby Vision" in corps and "Profil Dolby Vision 8.6" in corps    # la consigne et sa cause
    assert "DV 8.6" in corps and "3840 × 2160" in corps and "21 Go" in corps
    assert not ISO.search(corps)                                                          # date lisible, jamais AAAA-MM-JJ
    assert fiche.get_by_role("button", name="Bon", exact=False).count() >= 1
    assert page.evaluate("document.activeElement.textContent.trim()") == "Fermer"        # le focus est dans la fiche
    sans_debordement(page)
    page.keyboard.press("Escape")                                                         # Échap : retour à la liste d'où l'on vient
    fiche.wait_for(state="detached")
    assert page.evaluate("location.hash").startswith("#/a-traiter")
    assert page.get_by_role("group", name="Ce qui attend une décision").get_by_role("button", name="À vérifier : 2").get_attribute("aria-pressed") == "true"
    page.get_by_role("link", name="Film plein cadre à bandes (2030)", exact=True).click()
    fiche.wait_for()
    fiche.get_by_role("button", name="Fermer").click()                                    # « Fermer » : le même retour
    fiche.wait_for(state="detached")
    assert page.evaluate("location.hash").startswith("#/a-traiter")
    assert erreurs == []
    page.close()


def test_fiche_ouverte_par_son_adresse_revient_a_la_salle(navigateur, adresse):
    page, erreurs = ouvrir(navigateur, adresse, "pc", f"film/{film_id('Film propre un (2030)')}")
    fiche = page.get_by_role("dialog")
    fiche.get_by_role("heading", name=re.compile("^Film propre un")).wait_for()
    assert "historique" in texte(fiche).lower() and "Rien n'a encore été fait" in texte(fiche)
    assert fiche.get_by_role("link", name=re.compile("Ouvrir dans")).count() == 0         # Plex et Radarr ne sont pas reliés
    fiche.get_by_role("button", name="Fermer").click()
    fiche.wait_for(state="detached")
    assert page.evaluate("location.hash") == "#/salle"
    page.goto(adresse + "/#/film/999999")                                                 # film inconnu : une phrase, jamais une erreur de page
    page.get_by_text("Ce film n'est plus dans la salle.").wait_for()
    assert [e for e in erreurs if "404" not in e] == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_verdict_bon_puis_annuler_dans_le_journal(navigateur, adresse, taille):
    titre = "Film à vérifier huit six (2030) (tt7654321)"
    try:
        page, erreurs = ouvrir(navigateur, adresse, taille, f"film/{film_id(titre)}")
        fiche = page.get_by_role("dialog")
        bon = fiche.get_by_role("button", name=re.compile("^Bon"))
        bon.wait_for()
        assert bon.evaluate("e => getComputedStyle(e).backgroundColor") != "rgba(0, 0, 0, 0)"      # famille Valider : fond plein
        assert fiche.get_by_role("button", name=re.compile("^Bande visible")).count() == 1
        bon.click()
        page.get_by_text("Noté : pas de bande.").wait_for()
        fiche.get_by_text("DV correct", exact=True).wait_for()                                # l'état de la fiche suit
        assert "Vérifié à l'image" in texte(fiche)
        sans_debordement(page)
        fiche.get_by_role("button", name="Fermer").click()
        page.goto(adresse + "/#/a-traiter")
        page.get_by_role("group", name="Ce qui attend une décision").get_by_role("button", name="À vérifier : 1").wait_for()
        assert page.get_by_role("link", name=f"À traiter, {A_TRAITER - 1}").count() == 1       # le film sort d'À traiter
        # Journal : la ligne du verdict, et « Annuler » remet le film dans À traiter
        page.goto(adresse + "/#/reglages")
        journal = ouvrir_journal(page)
        ligne_verdict = journal.locator("li", has_text="Verdict sur « Film à vérifier huit six (2030) »").filter(has=page.get_by_role("button", name="Annuler")).first
        ligne_verdict.wait_for()
        assert not ISO.search(texte(ligne_verdict)) and "tt7654321" not in texte(ligne_verdict)
        maintenir(page, ligne_verdict.get_by_role("button", name="Annuler"), taille)   # premier verdict : annuler l'efface
        journal.get_by_text("Annulé.").first.wait_for()
        page.goto(adresse + "/#/a-traiter")
        page.get_by_role("group", name="Ce qui attend une décision").get_by_role("button", name="À vérifier : 2").wait_for()
        assert page.get_by_role("link", name=f"À traiter, {A_TRAITER}").count() == 1
        sans_debordement(page)
        assert erreurs == []
        page.close()
    finally:
        restaurer_film(titre)

@pytest.mark.parametrize("taille", TAILLES)
def test_verdict_bande_visible_garde_le_film_signale(navigateur, adresse, taille):
    titre = "Film à vérifier huit six (2030) (tt7654321)"
    try:
        page, erreurs = ouvrir(navigateur, adresse, taille, "a-traiter")
        page.get_by_role("group", name="Ce qui attend une décision").get_by_role("button", name="À vérifier : 2").click()
        film = ligne(page, "Film à vérifier huit six (2030)")
        film.get_by_role("button", name=re.compile("^Bande visible")).click()               # sur la ligne même, sans ouvrir la fiche
        page.get_by_text("Noté : bande visible.").wait_for()
        film.get_by_text("Bande visible", exact=True).wait_for()                            # la mention reste sur la ligne
        assert film.get_by_role("button", name=re.compile("^Bande visible")).count() == 0   # déjà noté
        assert page.get_by_role("link", name=f"À traiter, {A_TRAITER}").count() == 1        # il reste dans À traiter
        sans_debordement(page)
        assert erreurs == []
        page.close()
    finally:
        restaurer_film(titre)


# ------------------------------------------------------------------ échecs d'analyse

@pytest.mark.parametrize("taille", TAILLES)
def test_echecs_d_analyse_phrase_lisible_et_gestes_dans_l_ordre_de_la_cause(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille, "a-traiter?tuile=echec-analyse")
    liste = page.get_by_role("list", name="Films")
    liste.locator("li").nth(2).wait_for()
    corps = texte(liste)
    assert "ErreurOutil" not in corps and "Invalid PPS index" not in corps               # jamais le message brut de l'outil
    assert "dovi_tool n'a pas pu lire le flux vidéo" in corps
    assert "en 30 min" in corps and "l'analyse a été arrêtée" in corps
    delai = ligne(page, "Film trop long (2030)")
    flux = ligne(page, "Film flux abîmé (2030)")
    # « n'a pas fini » : plus de temps d'abord ; fichier abîmé : retélécharger d'abord ; Ignorer toujours dernier
    assert gestes_de(delai) == ["Relancer avec plus de temps", "Relancer l'analyse", "Retélécharger (Radarr)", "Ignorer"]
    assert gestes_de(flux) == ["Retélécharger (Radarr)", "Relancer l'analyse", "Ignorer"]
    assert not ISO.search(corps)
    sans_debordement(page)
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_fiche_d_un_echec_detail_replie_gestes_et_retelecharger_refuse_en_lecture_seule(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille, f"film/{film_id('Film flux abîmé (2030)')}")
    fiche = page.get_by_role("dialog")
    fiche.get_by_text("dovi_tool n'a pas pu lire le flux vidéo (fichier probablement abîmé).").wait_for()
    detail = fiche.locator("details", has_text="Détail")
    assert detail.get_attribute("open") is None                                         # le texte brut est replié
    detail.locator("summary").click()
    assert "Invalid PPS index" in texte(detail)
    assert gestes_de(fiche) == ["Retélécharger (Radarr)", "Relancer l'analyse", "Ignorer"]
    retelecharger = fiche.get_by_role("button", name="Retélécharger (Radarr)")           # la première icône, même sous 400 px
    assert retelecharger.is_disabled()                                                  # démonstration en lecture seule
    fiche.get_by_text("Retélécharger : lecture seule, rien n'est écrit dans Radarr.").wait_for()
    # le serveur refuse aussi, avant toute trace dans le journal
    statut = page.evaluate("""fetch('/api/films/%d/retelecharger', {method: 'POST', headers: {'Content-Type': 'application/json'},
                              body: '{}'}).then(r => r.status)""" % film_id("Film flux abîmé (2030)"))
    assert statut == 409
    sans_debordement(page)
    assert erreurs == [] or all("409" in e for e in erreurs)
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_relancer_l_analyse_avec_plus_de_temps(navigateur, adresse, taille):
    titre = "Film trop long (2030)"
    try:
        page, erreurs = ouvrir(navigateur, adresse, taille, "a-traiter?tuile=echec-analyse")
        film = ligne(page, titre)
        film.wait_for()
        groupe = film.get_by_role("group", name="Gestes sur ce film")
        if taille == "pc":
            groupe.get_by_role("button", name="Relancer avec plus de temps").click()
        else:                                                                           # sous 400 px : une icône au plus, puis « ⋯ »
            groupe.get_by_role("button", name="Plus d'actions").click()
            groupe.get_by_role("button", name="Relancer avec plus de temps").click()
        page.get_by_text("L'analyse repart avec trois fois plus de temps.").wait_for()
        page.get_by_role("group", name="Ce qui attend une décision").get_by_role("button", name="Échecs d'analyse : 2").wait_for()
        assert ligne(page, titre).count() == 0                                          # il n'est plus en échec : il attend son tour
        sans_debordement(page)
        assert erreurs == []
        page.close()
    finally:
        restaurer_film(titre)


@pytest.mark.parametrize("taille", TAILLES)
def test_ignorer_un_echec_puis_annuler_dans_le_journal(navigateur, adresse, taille):
    titre = "Film trop long (2030)"
    try:
        page, erreurs = ouvrir(navigateur, adresse, taille, f"film/{film_id(titre)}")
        fiche = page.get_by_role("dialog")
        fiche.get_by_role("group", name="Gestes sur ce film").wait_for()
        groupe = fiche.get_by_role("group", name="Gestes sur ce film")
        if taille == "pc":
            groupe.get_by_role("button", name="Plus d'actions").click()                  # Ignorer : le quatrième, dans le menu
        else:
            groupe.get_by_role("button", name="Plus d'actions").click()
        groupe.get_by_role("menuitem", name="Ignorer").click()
        page.get_by_text("Film ignoré : il ne compte plus dans À traiter.").wait_for()
        fiche.get_by_text(re.compile("Ignoré")).first.wait_for()      # la fiche se relit après l'annonce
        fiche.get_by_role("button", name="Fermer").click()
        page.goto(adresse + "/#/a-traiter")
        page.get_by_role("group", name="Ce qui attend une décision").get_by_role("button", name="Échecs d'analyse : 2").wait_for()
        page.goto(adresse + "/#/reglages")
        ligne_ignore = ouvrir_journal(page).locator("li", has_text="ignoré : il ne compte plus dans À traiter").filter(has=page.get_by_role("button", name="Annuler")).first
        ligne_ignore.wait_for()
        ligne_ignore.get_by_role("button", name="Annuler").click()
        page.get_by_role("region", name="Journal").get_by_text("Annulé.").first.wait_for()
        page.goto(adresse + "/#/a-traiter")
        page.get_by_role("group", name="Ce qui attend une décision").get_by_role("button", name="Échecs d'analyse : 3").wait_for()
        sans_debordement(page)
        assert erreurs == []
        page.close()
    finally:
        restaurer_film(titre)


# ------------------------------------------------------------------ file de corrections

@pytest.mark.parametrize("taille", TAILLES)
def test_file_de_corrections_visible_retirer_et_ajouter(navigateur, adresse, taille):
    """0.5.0 : la file sous les corrections (titre, « auto », Retirer maintenu), pause et sa raison ; « Ajouter à la file »
    sur la ligne de « À corriger » quand la file n'est pas vide. La démonstration est en lecture seule : la file est en pause."""
    from app import main
    base = main.ETAT["base"]
    variable = base._lire("SELECT * FROM films WHERE titre = 'Film à format variable (2030)'")[0]
    base.file_ajouter(variable, "auto")
    try:
        page, erreurs = ouvrir(navigateur, adresse, taille)
        corrections = page.get_by_role("region", name="Corrections")
        corrections.get_by_text("File en pause : Lecture seule", exact=False).wait_for()
        file = corrections.get_by_role("list", name="File de corrections")
        file.get_by_text("Film à format variable (2030) auto").wait_for()
        assert "auto" in file.inner_text() and "1." in file.inner_text()
        assert corrections.get_by_role("button", name="Tout ajouter à la file").count() == 0   # le geste est dans À traiter
        retirer = file.get_by_role("button", name=re.compile("^Retirer Film à format variable"))
        assert retirer.bounding_box()["height"] >= 44
        sans_debordement(page)
        # À traiter › À corriger : film en file (position, Retirer), autre film « Ajouter à la file » (refusé : lecture seule)
        page.goto(adresse + "/#/a-traiter")
        dans_file = ligne(page, "Film à format variable (2030)")
        dans_file.get_by_text("En file, position 1.").wait_for()
        dans_file.get_by_role("button", name=re.compile("^Retirer de la file")).wait_for()
        autre = ligne(page, "Film recadré (2030)")
        autre.get_by_role("button", name=re.compile("^Ajouter à la file")).click()
        autre.get_by_text("Lecture seule", exact=False).wait_for()
        sans_debordement(page)
        page.goto(adresse + "/#/salle")
        corrections.get_by_role("list", name="File de corrections").wait_for()
        maintenir(page, corrections.get_by_role("button", name=re.compile("^Retirer Film à format variable")), taille)
        corrections.get_by_text("« Film à format variable (2030) » retiré de la file.").wait_for()
        file.wait_for(state="detached")
        assert corrections.get_by_text("File en pause", exact=False).count() == 0
        sans_debordement(page)
        assert erreurs == []
        page.close()
    finally:
        base.file_retirer(variable["id"])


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


# ------------------------------------------------------------------ Connexion, Réglages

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
def test_reglages_blocs_journal_etat_version_et_parcours(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille, "reglages")
    assert page.get_by_role("heading", level=1).inner_text() == "Réglages"
    titres = [h.inner_text() for h in page.get_by_role("main").get_by_role("heading", level=2).all()]
    # La correction, puis le commun dans l'ordre : Restaurer, Journal, état
    assert titres[:4] == ["La correction", "Restaurer les réglages", "Journal", "État"]
    assert "Journal des corrections" not in texte(page.get_by_role("main"))            # remplacé par le Journal commun
    etat = page.get_by_role("region", name="État")
    etat.get_by_text("écriture possible").wait_for()                                   # le dossier de données (GET /api/etat)
    assert "lecture seule" in texte(etat) and "dovi_tool" in texte(etat)
    assert not re.search(r"PROJECTIONNISTE_|MAISON_", texte(page.get_by_role("main")))   # jamais le nom d'une variable
    page.get_by_role("button", name=f"Nouveautés de la version {VERSION}").first.wait_for()
    correction = page.get_by_role("region", name="La correction")
    correction.get_by_role("button", name="Relancer le parcours").click()
    # « Relancer » remet aussi en file les échecs d'analyse (3 non ignorés + 1 ignoré, remis en file aussi) ; on remet l'état d'avant
    correction.get_by_text(re.compile(f"Parcours terminé : {TOTAL} fichiers vus, 0 nouveau, 0 modifié, 0 retiré, ")).wait_for()
    assert not ISO.search(texte(correction))
    for t in ("Film illisible (2030)", "Film trop long (2030)", "Film flux abîmé (2030)", "Film ignoré (2030)"):
        restaurer_film(t)
    page.get_by_role("region", name="Restaurer les réglages").wait_for()
    sans_debordement(page)
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_reglages_interrupteur_correction_automatique(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille, "reglages")
    bloc = page.get_by_role("region", name="La correction")
    interrupteur = bloc.get_by_role("switch", name=re.compile("^Correction"))
    interrupteur.wait_for()
    assert interrupteur.get_attribute("aria-checked") == "false"            # éteint par défaut
    assert interrupteur.bounding_box()["height"] >= 28
    enregistrer = bloc.get_by_role("button", name="Enregistrer")
    assert enregistrer.get_attribute("aria-disabled") == "true"             # rien n'a changé : pourtour seul, pas de bouton plein
    assert enregistrer.evaluate("e => getComputedStyle(e).backgroundColor") == "rgba(0, 0, 0, 0)"
    interrupteur.click()
    assert interrupteur.get_attribute("aria-checked") == "true"
    assert enregistrer.get_attribute("aria-disabled") is None               # quelque chose à enregistrer : plein
    enregistrer.click()
    bloc.get_by_text("Réglage enregistré.").wait_for()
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
def test_restaurer_les_reglages(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille, "reglages")
    bloc = page.get_by_role("region", name="Restaurer les réglages")
    bloc.get_by_role("button", name="Voir les sauvegardes").click()
    choix = bloc.locator("#date-sauvegarde")
    choix.wait_for()
    assert choix.locator("option").all_inner_texts() == ["7 déc. 2026", "6 déc. 2026"]    # jamais AAAA-MM-JJ
    bloc.get_by_text("Rien ne diffère des réglages actuels.").wait_for()
    sans_debordement(page)
    assert erreurs == []
    page.close()


# ------------------------------------------------------------------ charte : contraste, dates, boutons

def _rvb(page, couleur):
    """Une couleur CSS (oklch, #hex…) en [r, v, b] 0-255, par un canevas."""
    return page.evaluate("""c => { const k = document.createElement('canvas'); k.width = k.height = 1;
        const x = k.getContext('2d'); x.fillStyle = c; x.fillRect(0, 0, 1, 1); return Array.from(x.getImageData(0, 0, 1, 1).data).slice(0, 3) }""", couleur)


def _luminance(rvb):
    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, v, b = (lin(x) for x in rvb)
    return 0.2126 * r + 0.7152 * v + 0.0722 * b


def _contraste(a, b):
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_contraste_de_la_couleur_de_l_appli(navigateur, adresse):
    """Charte 0.17.0 : --app-texte (texte, compteur, focus) fait au moins 4,5:1 sur la carte ; --app-contraste (texte posé sur
    le violet) au moins 4,5:1 sur --app ; --app (pourtour des boutons) au moins 3:1 sur la carte."""
    page, erreurs = ouvrir(navigateur, adresse, "pc")
    css = page.evaluate("""() => { const s = getComputedStyle(document.documentElement);
        return ['--app', '--app-texte', '--app-contraste', '--card'].map(n => s.getPropertyValue(n).trim()) }""")
    app, texte_app, contraste_app, carte = (_rvb(page, c) for c in css)
    assert app == [112, 93, 200]                                                           # le violet cinéma #705dc8
    assert _contraste(texte_app, carte) >= 4.5
    assert _contraste(contraste_app, app) >= 4.5
    assert _contraste(app, carte) >= 3
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_aucun_identifiant_ni_date_machine_ni_nom_de_variable_dans_les_listes(navigateur, adresse, taille):
    page, erreurs = ouvrir(navigateur, adresse, taille, "a-traiter")
    page.get_by_role("list", name="Films").wait_for()
    for tuile in ("À vérifier : 2", "Échecs d'analyse : 3", "À corriger : 2"):
        page.get_by_role("group", name="Ce qui attend une décision").get_by_role("button", name=tuile).click()
        page.get_by_role("list", name="Films").locator("li").first.wait_for()
        corps = texte(page.get_by_role("main"))
        assert not IMDB.search(corps) and not ISO.search(corps) and "ErreurOutil" not in corps
    sans_debordement(page)
    assert erreurs == []
    page.close()


# ------------------------------------------------------------------ deuxième vague (revue d'Ultron)

@pytest.mark.parametrize("taille", TAILLES)
def test_a_traiter_pour_information_a_part_et_jamais_ouvert_d_office(navigateur, adresse, taille):
    """U17 : les tuiles « pour information » ne sont pas parmi celles qui attendent une décision, et la liste ouverte
    d'office est celle d'une décision."""
    page, erreurs = ouvrir(navigateur, adresse, taille, "a-traiter")
    groupe = page.get_by_role("group", name="Ce qui attend une décision")
    groupe.get_by_role("button", name="À corriger : 2").wait_for()
    assert not any("VFQ" in (b.get_attribute("aria-label") or "") for b in groupe.get_by_role("button").all())
    info = page.get_by_role("region", name="Pour information")
    info.get_by_role("button", name="VFQ écartés : 2").wait_for()
    assert [b.get_attribute("aria-pressed") for b in info.get_by_role("button").all()] == ["false", "false"]
    assert groupe.get_by_role("button", name="À corriger : 2").get_attribute("aria-pressed") == "true"
    assert info.get_by_role("list").count() == 0                                        # rien n'est ouvert dans ce bloc
    # le bloc est sous les décisions
    haut_info = info.bounding_box()["y"]
    assert haut_info > groupe.bounding_box()["y"]
    info.get_by_role("button", name="VFQ écartés : 2").click()
    info.get_by_role("list", name="Contrôles d'import").wait_for()
    assert erreurs == []
    page.close()


def test_a_traiter_rien_a_traiter_ne_compte_que_les_decisions(navigateur, adresse):
    """U17 : s'il ne reste que des tuiles « pour information », l'écran dit « Rien à traiter. » et n'ouvre aucune liste."""
    from app import main
    with main.ETAT["base"].transaction() as c:
        c.execute("UPDATE films SET ignore = 1 WHERE etat IN ('a_corriger', 'a_verifier', 'echec')")
    main.A_TRAITER.oublier()
    saved = main._resume_langue
    try:
        main._resume_langue = lambda: {**saved(), "controles": {"ecarte": 2}, "equipes": 0}
        main.A_TRAITER.oublier()
        page, erreurs = ouvrir(navigateur, adresse, "pc", "a-traiter")
        page.get_by_text("Rien à traiter.").wait_for()
        info = page.get_by_role("region", name="Pour information")
        info.get_by_role("button", name="VFQ écartés : 2").wait_for()
        assert info.get_by_role("button", name="VFQ écartés : 2").get_attribute("aria-pressed") == "false"
        assert info.get_by_role("list").count() == 0
        page.close()
    finally:
        main._resume_langue = saved
        with main.ETAT["base"].transaction() as c:
            c.execute("UPDATE films SET ignore = 0 WHERE etat IN ('a_corriger', 'a_verifier', 'echec')")
            c.execute("UPDATE films SET ignore = 1 WHERE titre = 'Film ignoré (2030)'")
        main.A_TRAITER.oublier()


@pytest.mark.parametrize("taille", TAILLES)
def test_salle_ignores_cliquables_filtrent_la_liste(navigateur, adresse, taille):
    """U19 : « 1 ignoré » dans la ligne du stock filtre la liste sur /api/films?ignores=oui."""
    page, erreurs = ouvrir(navigateur, adresse, taille, "salle")
    stock = page.locator("[data-stock]")
    bouton = stock.get_by_role("button", name="ignoré : 1")
    bouton.wait_for()
    demandes = []
    page.on("request", lambda r: demandes.append(r.url) if "/api/films?" in r.url else None)
    bouton.click()
    ligne(page, "Film ignoré (2030)").wait_for()
    # la liste filtrée remplace la liste complète un instant après le clic : attendre qu'il ne reste qu'une ligne
    page.wait_for_function("() => { const l = document.querySelector('[aria-label=\"Films\"]'); return l && l.querySelectorAll('li').length === 1 }")
    assert page.get_by_role("list", name="Films").locator("li").count() == 1
    assert bouton.get_attribute("aria-pressed") == "true"
    assert any("ignores=oui" in u for u in demandes)
    bouton.click()
    ligne(page, "Film recadré (2030)").wait_for()
    assert bouton.get_attribute("aria-pressed") == "false"
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_liste_des_echecs_dit_aussi_la_lecture_seule(navigateur, adresse, taille):
    """U16 : sous la rangée d'icônes d'une ligne, la phrase de refus de Retélécharger (charte § 11)."""
    page, erreurs = ouvrir(navigateur, adresse, taille, "a-traiter?tuile=echec-analyse")
    flux = ligne(page, "Film flux abîmé (2030)")
    flux.get_by_text("Retélécharger : lecture seule, rien n'est écrit dans Radarr.").wait_for()
    assert page.get_by_role("list", name="Films").locator("[data-lecture-seule]").count() >= 2
    sans_debordement(page)
    assert erreurs == []
    page.close()


@pytest.mark.parametrize("taille", TAILLES)
def test_verdict_envoie_la_signature_du_film(navigateur, adresse, taille):
    """U10 : le corps du POST /verdict porte la signature lue avec le film (fiche et ligne d'À traiter)."""
    titre = "Film à vérifier huit six (2030) (tt7654321)"
    try:
        page, erreurs = ouvrir(navigateur, adresse, taille, "a-traiter")
        page.get_by_role("group", name="Ce qui attend une décision").get_by_role("button", name="À vérifier : 2").click()
        film = ligne(page, "Film à vérifier huit six (2030)")
        film.wait_for()
        signature = page.evaluate("fetch('/api/films/%d').then(r => r.json()).then(f => f.signature)" % film_id(titre))
        corps = []
        page.on("request", lambda r: corps.append(r.post_data) if r.url.endswith("/verdict") else None)
        film.get_by_role("button", name=re.compile("^Bande visible")).click()
        page.get_by_text("Noté : bande visible.").wait_for()
        assert corps and json.loads(corps[0]) == {"verdict": "bande", "signature": signature}
        assert erreurs == []
        page.close()
    finally:
        restaurer_film(titre)


@pytest.mark.parametrize("taille", TAILLES)
def test_verdict_refuse_si_le_film_a_change_montre_la_phrase(navigateur, adresse, taille):
    """U10 : le fichier change entre l'affichage et le clic : le serveur répond 409, la phrase s'affiche, la liste se relit."""
    titre = "Film à vérifier huit six (2030) (tt7654321)"
    try:
        page, erreurs = ouvrir(navigateur, adresse, taille, f"film/{film_id(titre)}")
        fiche = page.get_by_role("dialog")
        bon = fiche.get_by_role("button", name=re.compile("^Bon"))
        bon.wait_for()
        from app import main
        with main.ETAT["base"].transaction() as c:
            c.execute("UPDATE films SET mtime_ns = mtime_ns + 1 WHERE titre = ?", (titre,))
        bon.click()
        fiche.get_by_text(re.compile("a changé depuis l'affichage")).wait_for()
        assert "Noté : pas de bande." not in texte(page.locator("body"))
        fiche.get_by_role("button", name=re.compile("^Bon")).wait_for()                    # toujours à vérifier
        assert all("409" in e for e in erreurs)
        page.close()
    finally:
        restaurer_film(titre)


def test_gestes_film_efface_le_message_avant_chaque_geste():
    """U15 : le message d'erreur d'un geste précédent ne reste pas affiché quand on en fait un autre."""
    source = (Path(__file__).resolve().parent.parent / "frontend/src/lib/GestesFilm.svelte").read_text(encoding="utf-8")
    faire = source[source.index("async function faire"):source.index("const actions")]
    assert "message = ''" in faire.split("try {")[0]
