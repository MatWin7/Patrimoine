"""Une app allégée (D-198) : n'afficher que ce qui sert, et mener droit à ce qu'il faut corriger."""

import re

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect
pytestmark = pytest.mark.e2e


def filtrer(page, chemin, garder):
    """La réponse de la démo, sans les éléments que `garder` refuse."""

    def route(r):
        reponse = r.fetch()
        r.fulfill(response=reponse, json=[x for x in reponse.json() if garder(x)])

    page.route(chemin, route)


def sans_etranger(route):
    reponse = route.fetch()
    json = {**reponse.json(), "foreign_accounts": [], "custody_unknown": []}
    route.fulfill(response=reponse, json=json)


def cartes(page, onglet):
    return page.locator(f'[data-page="{onglet}"] > .card:visible').evaluate_all(
        "els => els.map((e) => e.dataset.card)"
    )


def test_gerer_en_deux_vues_un_seul_onglet(page):
    page.goto(f"{page.adresse}/#gerer")
    onglet = page.locator('#tabs [data-tab="gerer"]')
    expect(page.locator("#new-operation form")).to_be_visible()
    expect(page.locator("#accounts-list")).to_be_hidden()
    page.locator(".page-views:visible").get_by_role("link", name="Comptes et actifs").click()
    expect(page.locator("#accounts-list")).to_be_visible()
    expect(page.locator("#new-operation form")).to_be_hidden()
    expect(onglet).to_have_attribute("aria-current", "page")
    page.go_back()
    expect(page.locator("#new-operation form")).to_be_visible()


def test_un_livret_seul_ne_montre_que_l_utile(page):
    """Sans enveloppe, crypto, dette ni division : cartes et onglet cachés, mais nommés."""
    filtrer(page, "**/api/accounts", lambda a: a["kind"] == "livret")
    filtrer(page, "**/api/assets", lambda a: False)
    page.route("**/api/debts", lambda r: r.fulfill(json={"debts": [], "aave": []}))
    vide = {"splits": [], "proposed": [], "probable": []}
    page.route("**/api/splits", lambda r: r.fulfill(json=vide))
    page.goto(f"{page.adresse}/#fiscalite")
    expect(page.locator("#tax-others")).to_contain_text("dès que tu as un PEA")
    page.route("**/api/tax?*", sans_etranger)
    page.reload()
    expect(page.locator("#tax-foreign-hint")).to_contain_text("3916")
    expect(page.locator('[data-page="fiscalite"] [data-card="pea"]')).to_be_hidden()
    expect(page.locator("#form-tax")).to_be_hidden()
    expect(page.locator('#tabs [data-tab="crypto"]')).to_be_hidden()
    page.goto(f"{page.adresse}/#comptes")
    expect(page.locator("#debts-first")).to_be_visible()
    expect(page.locator("#debts-part")).to_be_hidden()
    expect(page.locator("#card-splits")).to_be_hidden()
    page.locator("#debts-first").click()
    expect(page.locator("#dlg-debt")).to_be_visible()


def test_fiscalite_nomme_les_enveloppes_absentes(page):
    filtrer(page, "**/api/accounts", lambda a: a["kind"] in ("pea", "livret"))
    page.goto(f"{page.adresse}/#fiscalite")
    expect(page.locator("#tax-others")).to_contain_text("assurance-vie, PER, compte-titres")
    assert "pea" in cartes(page, "fiscalite") and "per" not in cartes(page, "fiscalite")


def test_la_demo_montre_toutes_les_cartes(page):
    page.goto(f"{page.adresse}/#fiscalite")
    expect(page.locator('[data-page="fiscalite"] [data-card="comptes-etranger"]')).to_be_visible()
    assert {"pea", "assurance-vie", "per", "comptes-titres", "crypto"} <= set(
        cartes(page, "fiscalite")
    )
    expect(page.locator("#tax-others")).to_be_hidden()


def test_sante_ouvre_ce_qui_corrige(page):
    """D13 : l'opération, l'actif ou le compte s'ouvre sans quitter la page."""
    page.goto(f"{page.adresse}/#positions")
    expect(page.locator("#account-blocks .card").first).to_be_visible()
    ids = page.evaluate(
        "() => [lists.operations.find((o) => o.op_type === 'achat').id, lists.assets[0].id,"
        " lists.accounts[0].id]"
    )
    vide = {"account_id": None, "asset_id": None, "operation_id": None, "card": None}
    commun = {"check": "x", "severity": "info", "rank": 1, "label": "Point", "detail": "Détail"}
    ecran = {"page": "gerer", "page_label": "Gérer"}
    points = [
        {**vide, **commun, **ecran, "id": n, "subject": nom, cle: valeur}
        for n, (nom, cle, valeur) in enumerate(
            [
                ("Opération", "operation_id", ids[0]),
                ("Actif", "asset_id", ids[1]),
                ("Compte", "account_id", ids[2]),
                ("Carte", "card", "achats-programmes"),
            ]
        )
    ]
    page.route(
        "**/api/sante",
        lambda r: r.fulfill(json={"alerts": 0, "infos": 4, "points": points}),
    )
    page.goto(f"{page.adresse}/#sante")
    page.reload()
    ligne = page.locator("#sante-table tbody tr")
    for sujet, bouton, fenetre in (
        ("Opération", "Corriger", "#dlg-operation"),
        ("Actif", "Voir la fiche", "#dlg-asset"),
        ("Compte", "Voir la fiche", "#dlg-account"),
    ):
        ligne.filter(has_text=sujet).get_by_role("button", name=bouton).click()
        expect(page.locator(fenetre)).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator(fenetre)).to_be_hidden()
        assert page.url.endswith("#sante")
    ligne.filter(has_text="Carte").get_by_role("button", name="Gérer").click()
    expect(page.locator("#card-recurring")).to_be_in_viewport()


def test_verifier_mene_au_formulaire_d_operation(page):
    """« Vérifier » s'ouvre depuis « Comptes et actifs », la saisie est dans « Opérations »."""
    page.goto(f"{page.adresse}/#comptes")
    ligne = page.locator("#accounts-list tr", has_text="PEA démo")
    ligne.get_by_role("button", name="Vérifier").click()
    page.locator("#reconcile-lines tr", has_text="ETF Monde fictif").locator("input").fill("99999")
    page.locator("#form-reconcile button[type=submit]").click()
    page.get_by_role("button", name="Saisir l'achat").click()
    expect(page.locator("#new-operation [name=unit_price]")).to_be_focused()
    expect(page.locator("#new-operation [name=op_type]")).to_have_value("achat")


def test_alerte_un_seuil_pour_les_cryptos(page):
    """R5 : 2 % en bourse, 8 % en crypto ; un ancien réglage coupé reste coupé."""

    def variations(route):
        reponse = route.fetch()
        donnees = reponse.json()
        for p in donnees["positions"]:
            crypto = p["asset"] in ("Bitcoin fictif", "Ether fictif")
            p["day_change_pct"] = {"Bitcoin fictif": "5.00", "ETF Monde fictif": "3.00"}.get(
                p["asset"], "9.00" if crypto else "0.10"
            )
        for t in donnees["totals"].values():
            t["day_change_pct"] = "0.50"
        route.fulfill(response=reponse, json=donnees)

    page.route("**/api/portfolio*", variations)
    page.goto(f"{page.adresse}/#apercu")
    alerte = page.locator("#alert [data-text]")
    expect(alerte).to_contain_text("ETF Monde fictif")
    expect(alerte).to_contain_text("Ether fictif")
    expect(alerte).not_to_contain_text("Bitcoin fictif")


def test_dividendes_par_ligne_ou_par_mois(page):
    page.goto(f"{page.adresse}/#revenus")
    expect(page.locator("#income-lines-table")).to_be_visible()
    expect(page.locator("#income-calendar-table")).to_be_hidden()
    page.locator('#income-view [data-view="mois"]').click()
    expect(page.locator("#income-calendar-table")).to_be_visible()
    expect(page.locator("#income-lines-table")).to_be_hidden()
    page.locator('#income-view [data-view="totaux"]').click()  # choix gardé : remis au départ


def test_a_acheter_seulement_avec_un_versement(page):
    page.goto(f"{page.adresse}/#projection")
    expect(page.locator("#target-rows tr").first).to_be_visible()
    expect(page.locator("#target-buy-head")).to_be_hidden()
    page.locator("#form-target [name=contribution]").fill("500")
    expect(page.locator("#target-buy-head")).to_be_visible()
    colonnes = page.locator("#target-table thead th:visible").count()
    assert page.locator("#target-rows tr").first.locator("td").count() == colonnes


def test_reglages_un_formulaire_par_carte(page):
    """Chaque bouton n'enregistre que les champs de sa carte ; « Avancé » est replié."""
    envois = []

    def reglages(route):
        if route.request.method == "PUT":
            envois.append(route.request.post_data_json)
        route.continue_()

    page.route("**/api/settings", reglages)
    page.goto(f"{page.adresse}/#reglages")
    page.wait_for_load_state("networkidle")
    expect(page.locator("[name=price_ttl_minutes]")).to_be_hidden()
    securite = page.locator('[data-card="securite"]')
    avant = securite.locator("[name=backup_keep]").input_value()
    page.locator("#settings-advanced summary").click()
    page.locator("[name=price_ttl_minutes]").fill("17")
    for valeur in ("21", avant):  # réglage commun : remis comme avant
        securite.locator("[name=backup_keep]").fill(valeur)
        with page.expect_response(lambda r: r.request.method == "PUT"):
            securite.locator(".settings-form button[type=submit]").click()
        expect(securite.locator(".settings-state")).to_have_text(re.compile("Enregistré"))
    assert [list(e) for e in envois] == [["backup_keep"]] * 2
    # Une saisie en cours dans l'autre carte n'est ni envoyée ni effacée.
    expect(page.locator("[name=price_ttl_minutes]")).to_have_value("17")
    expect(page.locator("#inflation-rate")).to_be_visible()
