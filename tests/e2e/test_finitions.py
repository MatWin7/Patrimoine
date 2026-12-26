"""Finitions (D-199) : saisie crypto en fenêtre, chargement, chiffres et boutons semblables."""

import re

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect
pytestmark = pytest.mark.e2e


def test_blocs_gris_pendant_le_premier_chargement(page):
    """Rien d'arrivé : des blocs, ni « – » ni parenthèses vides ; tout part à la réponse."""
    blocage = re.compile(r"/api/(tax|portfolio)\b")
    page.route(blocage, lambda r: None)  # jamais de réponse
    page.goto(f"{page.adresse}/#fiscalite")
    fiscalite = page.locator('[data-page="fiscalite"]')
    expect(fiscalite).to_have_attribute("data-loading", "")
    expect(fiscalite.locator(".banner, .note").first).not_to_contain_text("()")
    page.wait_for_function("() => document.querySelector('[data-page=fiscalite] .kpis:empty')")
    page.unroute(blocage)
    page.reload()
    expect(fiscalite).not_to_have_attribute("data-loading", "")
    page.goto(f"{page.adresse}/#apercu")
    expect(page.locator('[data-page="apercu"]')).not_to_have_attribute("data-loading", "")
    expect(page.locator("#total-value")).to_contain_text("€")


def test_echec_retire_les_blocs_gris(page):
    erreur = {"status": 500, "json": {"detail": "Panne fictive."}}
    page.route("**/api/portfolio*", lambda r: r.fulfill(**erreur))
    page.goto(f"{page.adresse}/#apercu")
    expect(page.locator('[data-page="apercu"]')).not_to_have_attribute("data-loading", "")


def test_depot_aave_dans_une_fenetre(page):
    """Un refus garde la fenêtre et la saisie ; un double clic n'envoie qu'une demande."""
    envois = []

    def refuser(r):
        envois.append(r.request.post_data_json)
        page.wait_for_timeout(200)
        r.fulfill(status=422, json={"detail": "Refus fictif."})

    page.route("**/api/aave/lines/*/moves", refuser)
    page.goto(f"{page.adresse}/#crypto")
    page.locator("#placements-table").get_by_role("button", name="Déposer").first.click()
    fenetre = page.locator("#dlg-aave-move")
    expect(fenetre).to_be_visible()
    expect(fenetre.get_by_role("heading")).to_contain_text("Dépôt · Aave Ethereum démo")
    fenetre.locator("[name=quantity]").fill("12,5")
    fenetre.locator("button[type=submit]").dblclick()
    expect(page.get_by_text("Refus fictif.")).to_be_visible()
    expect(fenetre).to_be_visible()
    expect(fenetre.locator("[name=quantity]")).to_have_value("12,5")
    assert len(envois) == 1 and envois[0]["quantity"] == "12.5"
    fenetre.get_by_role("button", name="Annuler").click()
    expect(fenetre).to_be_hidden()


def test_reponse_lente_ne_ferme_pas_la_fenetre_rouverte(page):
    """Envoi abandonné en route, fenêtre rouverte pour une autre ligne : la saisie reste."""
    attente = []
    page.route("**/api/aave/lines/*/checks", lambda r: attente.append(r))
    page.goto(f"{page.adresse}/#crypto")
    verifier = page.locator("#placements-table").get_by_role("button", name="Vérifier")
    fenetre = page.locator("#dlg-aave-check")
    verifier.nth(0).click()
    fenetre.locator("[name=quantity]").fill("1,1")
    with page.expect_request("**/api/aave/lines/*/checks"):
        fenetre.locator("button[type=submit]").click()
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Abandonner").click()
    expect(fenetre).to_be_hidden()
    verifier.nth(1).click()
    fenetre.locator("[name=quantity]").fill("2,2")
    attente[0].fulfill(json={"gap": None})
    expect(page.get_by_text("Solde enregistré.")).to_be_visible()
    expect(fenetre).to_be_visible()
    expect(fenetre.locator("[name=quantity]")).to_have_value("2,2")


def test_double_clic_sur_suivre_un_depot(page):
    chaines, reserves = [{"chain_id": 8453, "name": "Base"}], []
    page.route("**/api/aave/reserves*", lambda r: r.fulfill(json=reserves))
    demandes = []

    def lent(r):
        demandes.append(r)
        page.wait_for_timeout(300)
        r.fulfill(json=chaines)

    page.route("**/api/aave/chains", lent)
    page.goto(f"{page.adresse}/#crypto")
    page.locator("#aave-new").dblclick()
    expect(page.locator("#dlg-aave-line")).to_be_visible()
    assert len(demandes) == 1


def test_verifier_un_solde_aave(page):
    page.goto(f"{page.adresse}/#crypto")
    page.locator("#placements-table").get_by_role("button", name="Vérifier").first.click()
    fenetre = page.locator("#dlg-aave-check")
    fenetre.locator("[name=quantity]").fill("1,1")
    fenetre.locator("button[type=submit]").click()
    expect(fenetre).to_be_hidden()
    expect(page.get_by_text(re.compile("Solde enregistré|Intérêts recalculés"))).to_be_visible()


@pytest.mark.parametrize("largeur", [1280, 1440])
def test_actions_crypto_entieres(page, largeur):
    page.set_viewport_size({"width": largeur, "height": 900})
    page.goto(f"{page.adresse}/#crypto")
    expect(page.locator("#placements-table").get_by_text("Déposer").first).to_be_visible()
    zone = page.locator(".table-scroll:has(#placements-table)")
    assert zone.evaluate("e => e.scrollWidth <= e.clientWidth")


def test_choix_du_zoom_en_pastille(page):
    page.goto(f"{page.adresse}/#apercu")
    page.locator('[data-zoom="allocation"]').click()
    choix = page.locator("#zoom-chips")
    par_compte = choix.get_by_role("button", name="Compte")
    par_compte.click()
    expect(par_compte).to_have_attribute("aria-pressed", "true")
    expect(choix.locator('[aria-pressed="true"]')).to_have_count(1)
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.locator("#zoom").evaluate("e => e.scrollWidth <= e.clientWidth")


def test_prix_quantite_et_gain_lisibles(page):
    page.goto(f"{page.adresse}/#positions")
    ligne = page.locator('[data-page="positions"] tbody tr', has_text="ETF Monde fictif").first
    expect(ligne).to_be_visible()
    texte = page.locator('[data-page="positions"] tbody').first.inner_text()
    assert not re.search(r",\d{9,}", texte)
    assert re.search(r"[+-−][\d\s\u202f]+,\d{2}", texte)


def premiere_operation(page, bouton):
    page.goto(f"{page.adresse}/#positions")
    page.locator(".account-view").first.get_by_role("button", name="Opérations").click()
    lignes = page.locator('[data-sort-id="operations-table"] tbody tr:visible', has_text="Achat")
    lignes.first.get_by_role("button", name=bouton).click()


def test_supprimer_dit_quelle_operation(page):
    premiere_operation(page, "Supprimer")
    question = page.locator("dialog[open]")
    expect(question).to_contain_text(re.compile(r"Supprimer .+ du \d{2}/\d{2}/\d{4} \?"))
    page.keyboard.press("Escape")


def test_prix_modifie_garde_la_virgule(page):
    premiere_operation(page, "Modifier")
    champ = page.locator("dialog[open] [name=unit_price]")
    expect(champ).to_have_value(re.compile(r"^\d+(,\d+)?$"))


def test_liste_des_actifs_remplit_sa_carte(page):
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto(f"{page.adresse}/#comptes")
    expect(page.locator("#assets-list tr").nth(7)).to_be_visible()
    vide = page.locator('[data-card="actifs"]').evaluate(
        """e => e.getBoundingClientRect().bottom
          - Math.max(...[...e.children].map((x) => x.getBoundingClientRect().bottom))"""
    )
    liste = page.locator('[data-card="actifs"] > .table-scroll').bounding_box()
    assert liste["height"] >= 419 and vide < 80
