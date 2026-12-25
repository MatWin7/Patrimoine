"""Ajouter un placement en une fenêtre (D-196) : chercher, choisir, dire combien, enregistrer."""

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect
pytestmark = pytest.mark.e2e


def resultat(nom, classe, **champs):
    vide = {"ticker": None, "coingecko_id": None, "isin": None, "place": None}
    return {**vide, "name": nom, "asset_class": classe, **champs}


ETF = resultat("ETF Planète fictif", "etf", ticker="PLANETE.PA", place="Paris")
ACTION = resultat("Société US fictive", "action", ticker="SOCUS", place="NYSE")
# La base sert à tous les essais : ceux qui veulent des titres jamais suivis ont les leurs.
ETF_NEUF = resultat("ETF Lagune fictif", "etf", ticker="LAGUNE.PA", place="Paris")
ACTION_NEUVE = resultat("Société Delta fictive", "action", ticker="SODEL", place="NYSE")


@pytest.fixture
def fenetre(page):
    """Fenêtre ouverte ; Yahoo répond 200 € l'ETF, 50 $ l'action ."""
    page.cherche, page.titres = [], [ETF, ACTION]

    def cherche(route):
        page.cherche.append(route.request.post_data_json["q"])
        route.fulfill(json=page.titres)

    def fiche(route):
        titre, prix, devise = (
            (ACTION, "50", "USD") if "SOCUS" in route.request.url else (ETF, "200", "EUR")
        )
        route.fulfill(
            json={**titre, "price": prix, "currency": devise, "exchange": "X", "facts": None}
        )

    page.route("**/api/placements/search", cherche)
    page.route("**/api/tickers/info?*", fiche)
    cours = {"price": "200", "currency": "EUR", "source": "yahoo"}
    page.route("**/api/quote?*", lambda r: r.fulfill(json=cours))
    page.goto(f"{page.adresse}/#comptes")
    page.wait_for_load_state("networkidle")
    page.locator('[data-add="asset"]').click()
    return page.locator("#form-asset")


def enregistrer(page, form, chemin):
    with page.expect_response(
        lambda r: r.request.method == "POST" and r.url.endswith(chemin)
    ) as attendu:
        form.get_by_role("button", name="Enregistrer").click()
    assert attendu.value.status == 201, attendu.value.text()
    expect(page.locator("#dlg-asset")).to_be_hidden()
    return attendu.value.request.post_data_json


def test_un_nom_un_compte_une_quantite(page, fenetre):
    form, valeur = fenetre, page.locator("#placement-worth")
    expect(form.locator("#placement-query")).to_be_focused()
    expect(form.get_by_role("button", name="Enregistrer")).to_be_disabled()
    expect(form.locator("[name=quantity]")).to_be_hidden()
    form.locator("#placement-query").press_sequentially("planete")
    form.get_by_role("button", name="ETF Planète fictif").click()
    assert page.cherche == ["planete"]  # une seule recherche, après la frappe
    expect(valeur).to_have_text("Cours : 200,00 €.")
    form.locator("[name=account_id]").select_option(label="PEA démo")
    form.locator("[name=quantity]").fill("2,5")
    expect(valeur).to_contain_text("500,00 €")
    expect(valeur).to_contain_text("ton gain part de zéro")
    envoi = enregistrer(page, form, "/api/assets")
    assert envoi["holding"]["quantity"] == "2.5"
    assert envoi["holding"]["unit_price"] == "200"  # prix de revient vide : le cours du jour
    ligne = page.locator("#assets-list tr", has_text="ETF Planète fictif")
    expect(ligne).to_be_visible()

    # Le même, déjà suivi : reconnu, et seule la quantité s'ajoute.
    page.locator('[data-add="asset"]').click()
    form.locator("#placement-query").fill("planete")
    form.get_by_role("button", name="ETF Planète fictif").click()
    expect(form.locator(".result", has_text="ETF Planète fictif")).to_have_count(1)
    expect(form.locator(".result", has_text="ETF Planète fictif")).to_contain_text("déjà suivi")
    form.locator("[name=account_id]").select_option(label="PEA démo")
    expect(valeur).to_contain_text("s'y ajoute")
    form.locator("[name=quantity]").fill("1")
    form.locator("[name=unit_price]").fill("150")
    envois = []
    page.on("request", lambda r: envois.append(r) if r.url.endswith("/holding") else None)
    form.get_by_role("button", name="Enregistrer").dblclick()  # une seule fois malgré tout
    expect(page.locator("#dlg-asset")).to_be_hidden()
    assert len(envois) == 1
    expect(ligne).to_have_count(1)

    # Les champs de l'ajout, cachés, n'empêchent pas de modifier ensuite.
    ligne.get_by_role("button", name="Modifier").click()
    form.locator("[name=name]").fill("ETF Planète renommé")
    form.get_by_role("button", name="Enregistrer").click()
    expect(page.locator("#assets-list tr", has_text="ETF Planète renommé")).to_be_visible()
    assert page.problemes == []


def test_action_en_dollars_prix_de_revient_en_euros(page, fenetre):
    form = fenetre
    form.locator("#placement-query").fill("societe us")
    form.get_by_role("button", name="Société US fictive").click()
    expect(page.locator("#placement-worth")).to_have_text("Cours : 50,00 USD.")
    form.locator("[name=account_id]").select_option(label="CTO démo")
    form.locator("[name=quantity]").fill("4")
    form.locator("[name=unit_price]").fill("40")
    expect(form.locator("[name=price_currency]")).to_have_value("EUR")
    envoi = enregistrer(page, form, "/api/assets")
    assert envoi["currency"] == "USD" and envoi["holding"]["in_euros"] is True
    assert page.problemes == []


def test_fonds_euros_en_un_ecran(page, fenetre):
    form = fenetre
    form.get_by_role("button", name="Fonds euros").click()
    form.locator("[name=name]").fill("Fonds euros fictif bis")
    form.locator("[name=account_id]").select_option(label="Assurance-vie démo")
    form.locator("[name=value]").fill("9 000")
    form.locator("[name=invested]").fill("8 000")
    envoi = enregistrer(page, form, "/api/assets")
    assert envoi["ticker"] is None
    assert envoi["holding"]["value"] == "9000" and envoi["holding"]["invested"] == "8000"
    expect(page.locator("#assets-list tr", has_text="Fonds euros fictif bis")).to_be_visible()
    assert page.problemes == []


def test_recherche_muette_puis_reessayer(page, fenetre):
    form, page.titres = fenetre, [ETF_NEUF, ACTION_NEUVE]
    page.route(
        "**/api/placements/search",
        lambda r: r.fulfill(status=502, json={"detail": "La recherche ne répond pas."}),
        times=1,
    )
    expect(form.get_by_role("button", name="Réessayer")).to_have_count(0)
    form.locator("#placement-query").fill("lagune")
    form.locator("#placement-query").press("Enter")  # ni envoi, ni attente
    form.get_by_role("button", name="Réessayer").click()
    expect(form.get_by_role("button", name="ETF Lagune fictif")).to_be_visible()
    form.locator("#placement-query").press("Enter")
    expect(form.locator("[name=account_id]")).to_be_focused()
    # Une autre recherche oublie le choix.
    form.locator("#placement-query").fill("autre")
    expect(form.get_by_role("button", name="Enregistrer")).to_be_disabled()
    form.get_by_role("button", name="Annuler").click()
    expect(page.locator("#dlg-asset")).to_be_hidden()
    assert page.problemes == []


def test_secteur_et_devise_suivent_le_choix(page, fenetre):
    """Changer d'avis ne garde pas le secteur du premier choix ; enregistrer attend la devise."""
    form, retenues = fenetre, []
    page.titres = [ETF_NEUF, ACTION_NEUVE]
    page.route(
        "**/api/tickers/info?*",
        lambda r: (
            retenues.append(r)
            if "SODEL" in r.request.url
            else r.fulfill(json={**ETF_NEUF, "price": "200", "currency": "EUR", "exchange": "X"})
        ),
    )
    form.locator("#placement-query").fill("fictif")
    form.get_by_role("button", name="Société Delta fictive").click()
    form.locator("[name=account_id]").select_option(label="CTO démo")
    form.locator("[name=quantity]").fill("3")
    form.locator("[name=unit_price]").fill("40")
    envois = []
    page.on("request", lambda r: envois.append(r) if r.url.endswith("/api/assets") else None)
    form.get_by_role("button", name="Enregistrer").click()
    page.wait_for_timeout(300)
    assert not [r for r in envois if r.method == "POST"]  # la devise n'est pas encore connue
    retenues.pop().fulfill(status=404, json={"detail": "Titre introuvable."})
    expect(form.locator("[name=currency]")).to_be_visible()  # à écrire, jamais supposée
    expect(form.locator("[name=currency]")).to_have_value("")
    expect(form.locator("#asset-retry")).to_be_visible()
    secteur = form.locator("#asset-sector-model")
    secteur.select_option(index=1)
    form.get_by_role("button", name="ETF Lagune fictif").click()
    expect(secteur).to_have_value("auto")
    expect(form.locator("[name=currency]")).to_have_value("EUR")
