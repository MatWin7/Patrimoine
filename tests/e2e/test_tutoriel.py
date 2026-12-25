"""Tutoriel de premier lancement (D-190) : tout se passe, tout se reprend, rien d'impossible."""

import pytest

from app import acces
from tests.e2e.serveur import lancer

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect
pytestmark = pytest.mark.e2e


@pytest.fixture
def tutoriel(navigateur, tmp_path):
    """Premier lancement, profil fictif créé sans chiffrement : tutoriel ouvert sur les comptes."""
    with lancer(tmp_path, vide=True) as (url, secret, port):
        ctx = navigateur.new_context(viewport={"width": 1440, "height": 900}, locale="fr-FR")
        ctx.add_cookies([{"name": acces.cookie_name(port), "value": secret, "url": url}])
        page = ctx.new_page()
        page.problemes = []
        page.on("pageerror", lambda e: page.problemes.append(str(e)))
        page.goto(url)
        form = page.locator("#form-tutorial-profile")
        form.locator("[name=name]").fill("Camille")
        form.locator("[name=encrypt]").uncheck()
        cliquer(page, "Créer mon profil")
        titre(page, "Tes comptes")
        yield page
        assert page.problemes == []
        ctx.close()


def cliquer(page, nom):
    page.locator("#dlg-tutorial").get_by_role("button", name=nom, exact=True).click()


def titre(page, texte):
    expect(page.locator("#tutorial-title")).to_have_text(texte)


def ajouter_compte(page, type_):
    """Puce du type : le formulaire s'ouvre déjà rempli."""
    cliquer(page, f"+ {type_}")
    page.locator("#form-account").get_by_role("button", name="Enregistrer").click()
    expect(page.locator("#tutorial-content .start-list")).to_contain_text(type_)


def ajouter_etf(page):
    """Cherché par son nom : la fenêtre s'ouvre, l'ETF est choisi, reste à dire combien."""
    etf = {"ticker": "FICTIF.PA", "coingecko_id": None, "isin": None, "name": "ETF fictif"}
    etf |= {"asset_class": "etf", "place": "Paris"}
    fiche = {**etf, "currency": "EUR", "exchange": "Paris", "price": "120", "facts": None}
    page.route("**/api/placements/search", lambda r: r.fulfill(json=[etf]))
    page.route("**/api/tickers/info?*", lambda r: r.fulfill(json=fiche))
    cliquer(page, "Ajouter un placement")
    form = page.locator("#form-asset")
    form.locator("#placement-query").fill("etf fictif")
    form.get_by_role("button", name="ETF fictif").click()
    expect(page.locator("#placement-worth")).to_be_visible()
    return form


def test_toutes_les_etapes_se_passent(tutoriel):
    page = tutoriel
    cliquer(page, "Passer l'étape")
    titre(page, "Tes placements")
    expect(page.locator("#tutorial-content")).to_contain_text("Il faut d'abord un compte")
    cliquer(page, "Passer l'étape")
    titre(page, "Protéger tes données")
    cliquer(page, "Suivant")
    cliquer(page, "Terminer")
    carte = page.locator("#card-start")
    expect(carte).to_be_visible()
    expect(carte.get_by_role("button", name="données fictives")).to_be_visible()
    page.reload()
    expect(carte).to_be_visible()
    expect(page.locator("#dlg-tutorial")).to_be_hidden()  # ne revient pas tout seul
    carte.get_by_role("button", name="Reprendre").last.click()
    titre(page, "Tes placements")


def test_seule_la_croix_quitte_et_il_ne_revient_pas(tutoriel):
    page = tutoriel
    page.mouse.click(5, 5)
    for _ in range(3):  # au second appui, le navigateur se passe de l'accord de la page
        page.keyboard.press("Escape")
    expect(page.locator("#dlg-tutorial")).to_be_visible()
    with page.expect_response(lambda r: r.request.method == "PATCH"):
        cliquer(page, "Fermer")
    page.reload()
    expect(page.locator("#card-start")).to_be_visible()
    expect(page.locator("#dlg-tutorial")).to_be_hidden()


def test_plusieurs_comptes_puis_ce_que_je_detiens(tutoriel):
    """Livret et PEA : l'ETF arrive sur le PEA, en « Titres déjà détenus »."""
    page = tutoriel
    contenu = page.locator("#tutorial-content")
    ajouter_compte(page, "Livret")
    ajouter_compte(page, "PEA")
    cliquer(page, "Suivant")
    form = ajouter_etf(page)
    expect(form.locator("[name=account_id] option:checked")).to_have_text("PEA")  # le seul possible
    form.locator("[name=quantity]").fill("10")
    form.locator("[name=unit_price]").fill("100")
    form.get_by_role("button", name="Enregistrer").click()
    titre(page, "Tes placements")  # la fenêtre revient seule
    expect(contenu).to_contain_text("ETF fictif")
    cliquer(page, "Suivant")
    cliquer(page, "Suivant")
    expect(contenu).not_to_contain_text("Pour bien démarrer")
    cliquer(page, "Terminer")
    expect(page.locator("#card-start")).to_be_hidden()


def test_livret_seul_est_complet(tutoriel):
    page = tutoriel
    ajouter_compte(page, "Livret")
    cliquer(page, "Suivant")
    contenu = page.locator("#tutorial-content")
    expect(contenu).to_contain_text("rien d'autre à saisir")
    expect(contenu.get_by_role("button", name="Ajouter un placement")).to_have_count(0)
    cliquer(page, "Suivant")
    cliquer(page, "Suivant")
    cliquer(page, "Terminer")
    expect(page.locator("#card-start")).to_be_hidden()


def test_actif_sans_compte_qui_l_accepte(tutoriel):
    page = tutoriel
    ajouter_compte(page, "Crypto")
    cliquer(page, "Suivant")
    form = ajouter_etf(page)
    expect(page.locator("#placement-worth")).to_contain_text("Aucun de tes comptes")
    form.get_by_role("button", name="Enregistrer").click()  # suivi sans quantité
    contenu = page.locator("#tutorial-content")
    expect(contenu).to_contain_text("Aucun de tes comptes ne peut contenir « ETF fictif »")
    # L'actif en attente n'empêche pas d'en ajouter un autre.
    expect(contenu.get_by_role("button", name="Autre placement")).to_be_visible()
    cliquer(page, "Ajouter un compte")
    titre(page, "Tes comptes")
    ajouter_compte(page, "PEA")
    cliquer(page, "Suivant")
    cliquer(page, "Indiquer")  # la fenêtre s'ouvre sur l'actif en attente
    form.locator("[name=quantity]").fill("3")
    form.locator("[name=unit_price]").fill("100")
    form.get_by_role("button", name="Enregistrer").click()
    expect(contenu).to_contain_text("✓ ETF fictif")


def test_proteger_ses_donnees(tutoriel, tmp_path_factory):
    """Copie ailleurs et avis de mise à jour se règlent sans quitter le tutoriel."""
    page = tutoriel
    contenu = page.locator("#tutorial-content")
    expect(page.locator("#update-ask")).to_be_hidden()  # posée ici, pas dans l'avis (D-198)
    cliquer(page, "Passer l'étape")
    cliquer(page, "Passer l'étape")
    dossier = tmp_path_factory.mktemp("cle-usb")
    contenu.locator("[name=folder]").fill("pas-un-chemin-complet")
    cliquer(page, "Copier ici")
    expect(contenu.get_by_role("alert")).to_be_visible()
    contenu.locator("[name=folder]").fill(str(dossier))
    cliquer(page, "Copier ici")
    expect(contenu).to_contain_text(f"✓ {dossier}")
    cliquer(page, "Suivant")
    cliquer(page, "Précédent")
    expect(contenu).to_contain_text(f"✓ {dossier}")
    cliquer(page, "Non")
    expect(contenu).to_contain_text("Aucun avis")
    expect(page.locator("#update-ask")).to_be_hidden()


def test_reponse_aux_versions_garde_le_chemin_saisi(tutoriel):
    page = tutoriel
    cliquer(page, "Passer l'étape")
    cliquer(page, "Passer l'étape")
    page.locator("#tutorial-content [name=folder]").fill("/Volumes/Fictif")
    cliquer(page, "Non")
    expect(page.locator("#tutorial-content")).to_contain_text("Aucun avis")
    expect(page.locator("#tutorial-content [name=folder]")).to_have_value("/Volumes/Fictif")


def test_deux_livrets_et_un_nom_corrige(tutoriel):
    page = tutoriel
    liste = page.locator("#tutorial-content .start-list")
    ajouter_compte(page, "Livret")
    ajouter_compte(page, "Livret")
    expect(liste).to_contain_text("Livret 2")
    page.locator("#tutorial-content").get_by_role("button", name="Modifier").last.click()
    form = page.locator("#form-account")
    form.locator("[name=name]").fill("LDDS fictif")
    form.get_by_role("button", name="Enregistrer").click()
    expect(liste).to_contain_text("LDDS fictif")
    page.mouse.click(5, 5)  # à côté de la fenêtre : elle reste
    titre(page, "Tes comptes")


def test_reprendre_sans_profil_ramene_a_l_accueil(navigateur, tmp_path):
    """Accueil quitté : « Reprendre » crée d'abord le profil, pas de base en clair."""
    with lancer(tmp_path, vide=True) as (url, secret, port):
        ctx = navigateur.new_context(viewport={"width": 1440, "height": 900}, locale="fr-FR")
        ctx.add_cookies([{"name": acces.cookie_name(port), "value": secret, "url": url}])
        page = ctx.new_page()
        page.goto(url)
        titre(page, "Bienvenue")
        cliquer(page, "Fermer")
        page.locator("#card-start").get_by_role("button", name="Reprendre").first.click()
        titre(page, "Bienvenue")
        ctx.close()


def test_revenir_de_la_demo_a_son_profil(tutoriel):
    """Le bandeau de la Démo ramène au profil existant, sans proposer d'en créer un (D-195)."""
    page = tutoriel
    page.locator("#dlg-tutorial [data-close]").click()
    page.goto(page.url.split("#")[0] + "#reglages")
    page.get_by_role("button", name="+ Profil Démo").click()
    page.get_by_text("Profil Démo enregistré.").wait_for(timeout=30000)
    page.locator("#profile-toggle").click()
    page.locator("#profile-others").get_by_role("button", name="Démo").click()
    retour = page.locator("#demo-back")
    retour.wait_for()
    assert retour.inner_text() == "Revenir à Camille"
    assert page.locator("#demo-leave").is_hidden()
    retour.click()
    page.locator("#demo-banner").wait_for(state="hidden")
    expect(page.locator("#profile-toggle")).to_contain_text("Camille")
