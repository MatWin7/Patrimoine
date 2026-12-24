"""Tutoriel de premier lancement : chaque étape se passe sans rien créer (D-190)."""

import pytest

from app import acces
from tests.e2e.serveur import lancer

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect
pytestmark = pytest.mark.e2e


@pytest.fixture
def tutoriel(navigateur, tmp_path):
    """Premier lancement, profil fictif créé sans chiffrement : tutoriel ouvert à l'étape 2."""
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
        page.get_by_role("button", name="Commencer", exact=True).click()
        expect(page.locator("#tutorial-title")).to_have_text("Comment ça marche")
        yield page
        assert page.problemes == []
        ctx.close()


def cliquer(page, nom):
    page.locator("#dlg-tutorial").get_by_role("button", name=nom, exact=True).click()


def ajouter_compte(page, nom, type_):
    form = page.locator("#form-account")
    form.locator("[name=name]").fill(nom)
    form.locator("[name=kind]").select_option(type_)
    form.get_by_role("button", name="Enregistrer").click()


def test_toutes_les_etapes_se_passent(tutoriel):
    page = tutoriel
    titre = page.locator("#tutorial-title")
    contenu = page.locator("#tutorial-content")
    cliquer(page, "Suivant")
    expect(titre).to_have_text("Un compte par enveloppe")
    cliquer(page, "Passer l'étape")
    expect(titre).to_have_text("Un actif par ligne")
    cliquer(page, "Passer l'étape")
    expect(titre).to_have_text("Une première opération")
    expect(contenu).to_contain_text("il faut d'abord un compte et un actif")
    expect(contenu.get_by_role("button", name="Passer l'étape")).to_have_count(0)
    cliquer(page, "Suivant")
    expect(titre).to_have_text("Le tour des onglets")
    expect(contenu).to_contain_text("Pour bien démarrer")
    cliquer(page, "Terminer")
    cliquer(page, "Plus tard")  # la démo est proposée tant que le profil est vide
    expect(page.locator("#card-start")).to_be_visible()
    page.reload()
    expect(page.locator("#card-start")).to_be_visible()
    expect(page.locator("#dlg-tutorial")).to_be_hidden()  # ne revient pas tout seul


def ajouter_etf(page):
    form = page.locator("#form-asset")
    form.locator("[name=ticker]").fill("FICTIF.PA")
    form.locator("[name=name]").fill("ETF fictif")
    form.get_by_role("button", name="Enregistrer").click()


def test_ce_qui_manque_s_ajoute_depuis_l_etape_operation(tutoriel):
    page = tutoriel
    contenu = page.locator("#tutorial-content")
    cliquer(page, "Suivant")
    cliquer(page, "Passer l'étape")
    cliquer(page, "Passer l'étape")
    cliquer(page, "Ajouter un compte")
    ajouter_compte(page, "PEA fictif", "pea")
    expect(contenu).to_contain_text("il faut d'abord un actif")
    cliquer(page, "Ajouter un actif")
    ajouter_etf(page)
    expect(contenu.get_by_role("button", name="Saisir un achat")).to_be_visible()
    cliquer(page, "Passer l'étape")
    expect(page.locator("#tutorial-title")).to_have_text("Le tour des onglets")


def test_livret_seul_ne_propose_pas_d_achat(tutoriel):
    page = tutoriel
    contenu = page.locator("#tutorial-content")
    cliquer(page, "Suivant")
    cliquer(page, "Ajouter un compte")
    ajouter_compte(page, "Livret fictif", "livret")
    cliquer(page, "Suivant")
    expect(contenu).to_contain_text("Un livret n'a pas besoin d'actif")
    cliquer(page, "Passer l'étape")
    expect(contenu).to_contain_text("Ton livret est prêt")
    expect(contenu.get_by_role("button", name="Saisir un achat")).to_have_count(0)
    cliquer(page, "Suivant")
    expect(contenu).not_to_contain_text("Pour bien démarrer")
    # Un PEA et un ETF ajoutés ensuite : l'achat s'ouvre sur le PEA, pas sur le livret.
    cliquer(page, "Précédent")
    cliquer(page, "Ajouter un compte")
    ajouter_compte(page, "PEA fictif", "pea")
    cliquer(page, "Ajouter un actif")
    ajouter_etf(page)
    cliquer(page, "Saisir un achat")
    form = page.locator("#card-operation .op-form")
    expect(form.locator("[name=account_id] option:checked")).to_have_text("PEA fictif")
    expect(form.locator("[name=op_type]")).to_have_value("achat")
    expect(form.locator("[name=asset_id] option:checked")).to_contain_text("ETF fictif")
