"""Parcours de bout en bout sur la démo fictive, dans un vrai navigateur (D-160).

Ce que les tests de l'API ne voient pas : un fichier JS qui plante au chargement, un onglet qui
reste vide, un formulaire dont le bouton ne fait plus rien. Réseau coupé côté serveur.
"""

import re
from pathlib import Path

import httpx2
import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import entete_acces

pytestmark = pytest.mark.e2e

CSV = Path(__file__).resolve().parents[1] / "fixtures" / "import_fictif.csv"
ONGLETS = [
    "apercu",
    "performance",
    "visualisations",
    "projection",
    "revenus",
    "fiscalite",
    "crypto",
    "positions",
    "gerer",
    "comptes",
    "reglages",
    "sante",
]


def operations(page) -> int:
    return len(httpx2.get(f"{page.adresse}/api/operations", headers=entete_acces()).json())


@pytest.mark.parametrize("onglet", ONGLETS)
def test_onglet_sans_erreur(page, onglet):
    """Chaque onglet s'affiche, et ni la console, ni la page, ni l'API ne signalent d'erreur."""
    page.goto(f"{page.adresse}/#{onglet}")
    expect(page.locator(f'[data-page="{onglet}"]')).to_be_visible()
    page.wait_for_load_state("networkidle")
    assert page.problemes == []


def test_liste_des_onglets_complete(page):
    """Un onglet ajouté à la barre doit entrer dans ONGLETS ci-dessus."""
    page.goto(page.adresse)
    expect(page.locator("#tabs a").first).to_be_visible()
    dans_la_page = page.locator("#tabs a").evaluate_all("els => els.map(e => e.dataset.tab)")
    assert set(dans_la_page) <= set(ONGLETS)


def test_vue_d_ensemble_affiche_le_patrimoine(page):
    page.goto(f"{page.adresse}/#apercu")
    expect(page.locator('[data-page="apercu"]')).to_contain_text("€")
    expect(page.locator('[data-page="apercu"]')).not_to_contain_text("–")
    assert page.problemes == []


def test_alerte_du_jour_cite_chaque_actif_une_fois(page):
    """Le Bitcoin fictif, détenu sur deux comptes, n'est cité qu'une fois."""

    # Variation imposée : celle de la démo change avec la date et reste parfois sous le seuil.
    def forte_variation(route):
        reponse = route.fetch()
        donnees = reponse.json()
        lignes = [p for p in donnees["positions"] if p["asset"] == "Bitcoin fictif"]
        assert len(lignes) == 2
        for ligne in lignes:
            ligne["day_change_pct"] = "9.00"  # au-delà des 8 % des cryptos (D-198)
        route.fulfill(response=reponse, json=donnees)

    page.route("**/api/portfolio*", forte_variation)
    page.goto(f"{page.adresse}/#apercu")
    alerte = page.locator("#alert [data-text]")
    expect(alerte).to_contain_text("Bitcoin fictif")
    assert alerte.inner_text().count("Bitcoin fictif") == 1


def test_champs_fichier_dans_leur_cadre_sur_mobile(page):
    """À 390 px, un champ de fichier ne dépasse ni son formulaire ni l'écran."""
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{page.adresse}/#gerer")
    expect(page.locator("#form-import-start input[type=file]")).to_be_visible()
    champ = page.locator("#form-import-start input[type=file]").bounding_box()
    cadre = page.locator("#form-import-start").bounding_box()
    assert champ["x"] + champ["width"] <= cadre["x"] + cadre["width"] + 0.5


def test_saisie_d_une_operation(page):
    avant = operations(page)
    page.goto(f"{page.adresse}/#gerer")
    form = page.locator("#new-operation form")
    form.locator("[name=asset_id]").select_option(label="ETF Monde fictif (DEMO~MONDE.PA)")
    form.locator("[name=op_date]").fill("2026-11-02")
    form.locator("[name=quantity]").fill("2")
    form.locator("[name=unit_price]").fill("100")
    form.locator("button[type=submit]").click()
    expect(page.get_by_text("Achat enregistré.")).to_be_visible()
    assert operations(page) == avant + 1
    assert page.problemes == []


def test_dividendes_a_valider(page):
    """D-171 : impôt saisi déduit du montant, tri sans perdre la saisie, validation, ignoré revu."""
    avant = operations(page)
    page.goto(f"{page.adresse}/#revenus")
    lignes = page.locator("#dividends-table tbody tr")
    expect(lignes).to_have_count(3)
    expect(page.locator("#dividends-badge")).to_have_text("3")
    ligne = lignes.filter(has_text="PEA démo")
    brut = float(ligne.locator("[data-key$=amount]").input_value().replace(",", "."))
    ligne.locator("[data-key$=tax]").fill("1,50")
    net = f"{brut - 1.5:.2f}".replace(".", ",")
    expect(ligne.locator("[data-key$=amount]")).to_have_value(net)
    page.locator("#dividends-table th[data-sort=asset] button").click()
    expect(ligne.locator("[data-key$=amount]")).to_have_value(net)
    ligne.get_by_role("button", name="Valider").click()
    expect(
        page.get_by_text(re.compile("Dividende de ETF Émergents fictif, .* enregistré"))
    ).to_be_visible()
    expect(lignes).to_have_count(2)
    assert operations(page) == avant + 1
    page.locator("#dividends-skip-all").click()
    page.locator("#dlg-ask button[type=submit]").click()
    expect(page.locator("#card-dividends")).to_be_hidden()
    page.locator("#dividends-restore").click()
    expect(lignes).to_have_count(2)
    assert page.problemes == []


FICHE = {
    "ticker": "FAKE", "isin": None, "name": "Action fictive", "currency": "USD",
    "asset_class": "action", "exchange": "NYSE", "sector": "sante", "price": "100",
    "facts": {
        "currency": "USD", "low": "80", "high": "120.5", "rhythm": "trimestriel",
        "last": {"date": "2026-11-12", "amount": "0.75"}, "yearly": "3", "yield_pct": "3.00",
    },
}  # fmt: skip
COURS = {"price": "50", "currency": "USD", "source": "coingecko"}
JETON = {
    "id": "jeton-fictif", "name": "Jeton fictif", "rank": 3, "price": "50", "ath": "200",
    "ath_date": "2025-10-06", "from_ath_pct": "-75.00", "market_cap": "884546019119",
    "circulating": "20124390.6", "max_supply": "21000000",
}  # fmt: skip


def ouvrir_fiche(page):
    """Fiche d'un actif inconnu d'un relevé : tous les champs, sans recherche ni quantité."""
    page.evaluate("openAsset(null, {})")
    return page.locator("#form-asset")


def test_fiche_remplie_sans_clic(page):
    """D-172 : le ticker saisi suffit ; ce que l'utilisateur a rempli n'est jamais remplacé."""
    page.route("**/api/tickers/info?*", lambda r: r.fulfill(json=FICHE))
    page.goto(f"{page.adresse}/#comptes")
    page.wait_for_load_state("networkidle")
    form = ouvrir_fiche(page)
    form.locator("[name=ticker]").fill("fake")
    form.locator("[name=ticker]").press("Tab")
    expect(form.locator("[name=name]")).to_have_value("Action fictive")
    expect(form.locator("[name=currency]")).to_have_value("USD")
    expect(form.locator("[name=asset_class]")).to_have_value("action")
    expect(page.locator("#asset-fill-result")).to_contain_text("Cours trouvé : 100,00 USD")
    page.locator("#asset-more summary").click()
    expect(page.locator("#asset-facts")).to_contain_text("Trimestriel")
    form.get_by_role("button", name="Annuler").click()

    ouvrir_fiche(page)
    expect(page.locator("#asset-facts-box")).to_be_hidden()
    form.locator("[name=name]").fill("Mon nom")
    form.locator("[name=currency]").fill("EUR")
    form.locator("[name=ticker]").fill("fake")
    form.locator("[name=ticker]").press("Tab")
    expect(page.locator("#asset-fill-result")).to_contain_text("Yahoo cote en USD")
    expect(form.locator("[name=name]")).to_have_value("Mon nom")
    expect(form.locator("[name=currency]")).to_have_value("EUR")
    assert page.problemes == []


def test_crypto_remplie_par_son_symbole(page):
    """D-172 : le symbole propose les cryptos ; le choix met l'id, le nom et les repères."""
    choix = {"coin": None, "choices": [{"id": JETON["id"], "name": JETON["name"], "symbol": "FIC"}]}
    page.route(
        "**/api/coins/info?*",
        lambda r: r.fulfill(json=choix if "q=FIC" in r.request.url else {"coin": JETON}),
    )
    page.route("**/api/quote?*", lambda r: r.fulfill(json=COURS))
    page.goto(f"{page.adresse}/#comptes")
    page.wait_for_load_state("networkidle")
    form = ouvrir_fiche(page)
    form.locator("[name=asset_class]").select_option("crypto")
    form.locator("[name=coingecko_id]").fill("FIC")
    form.locator("[name=coingecko_id]").press("Tab")
    page.get_by_role("button", name="Jeton fictif · FIC").click()
    expect(form.locator("[name=coingecko_id]")).to_have_value("jeton-fictif")
    expect(form.locator("[name=name]")).to_have_value("Jeton fictif")
    expect(page.locator("#asset-fill-result")).to_contain_text("cours trouvé : 50,00 USD")
    page.locator("#asset-more summary").click()
    expect(page.locator("#asset-facts")).to_contain_text("n° 3 des cryptos")
    assert page.problemes == []


def test_dividendes_estimes(page):
    page.goto(f"{page.adresse}/#revenus")
    expect(page.locator("#forecast-table tbody tr").first).to_contain_text("vers le")
    page.locator("#forecast-table th[data-sort=next_date] button").click()
    assert page.problemes == []


def test_logo_de_la_banque_des_que_l_etablissement_change(page):
    """D-193 : l'établissement saisi suffit, sans recharger la page."""
    page.goto(f"{page.adresse}/#comptes")
    ligne = page.locator("#accounts-list tr").filter(has_text="CTO démo")
    expect(ligne.locator(".logo")).to_have_attribute("data-initials", "CD")
    ligne.get_by_role("button", name="Modifier").click()
    page.locator("#form-account [name=institution]").fill("BNP Paribas")
    page.locator("#form-account button[type=submit]").click()
    expect(ligne.locator(".logo img")).to_have_attribute("src", re.compile("^data:image/png"))


def test_logo_noir_ou_blanc_garde_un_fond_lisible(page, tmp_path):
    """D-193 : pas de rond ; un fond seulement sous un logo qui se perdrait dans le thème."""
    page.goto(f"{page.adresse}/#comptes")
    page.locator("#assets-list tr", has_text="Énergie Bêta").get_by_role(
        "button", name="Modifier"
    ).click()
    fonds = {}
    for couleur in ("white", "black", "orange"):
        fichier = tmp_path / f"{couleur}.svg"
        fichier.write_text(
            "<svg xmlns='http://www.w3.org/2000/svg' width='100' height='100'>"
            f"<circle cx='50' cy='50' r='40' fill='{couleur}'/></svg>",
            encoding="utf-8",
        )
        avant = page.locator("#asset-logo img").get_attribute("src") if fonds else ""
        page.locator("#asset-logo-input").set_input_files(fichier)
        expect(page.locator("#asset-logo img")).not_to_have_attribute("src", avant)
        page.wait_for_timeout(200)  # image décodée, fond posé
        for theme in ("light", "dark"):
            fonds[couleur, theme] = page.evaluate(
                """(theme) => {
                  document.documentElement.dataset.theme = theme;
                  return getComputedStyle(document.getElementById("asset-logo")).backgroundColor;
                }""",
                theme,
            )
    rien = "rgba(0, 0, 0, 0)"
    assert fonds == {
        ("white", "light"): "rgb(24, 24, 27)",
        ("white", "dark"): rien,
        ("black", "light"): rien,
        ("black", "dark"): "rgb(255, 255, 255)",
        ("orange", "light"): rien,
        ("orange", "dark"): rien,
    }


def test_point_de_couleur_devant_le_logo(page):
    """D-193 : la couleur des graphiques reste visible, qu'il y ait un logo ou des initiales."""
    page.goto(f"{page.adresse}/#comptes")
    for liste in ("accounts-list", "assets-list"):
        page.wait_for_function(  # couleurs posées quand les parts sont chargées
            """(liste) => {
              const points = [...document.querySelectorAll(`#${liste} .badge .dot`)];
              return new Set(points.map((p) => getComputedStyle(p).backgroundColor)).size > 2;
            }""",
            arg=liste,
        )
    expect(page.locator("#debts-list .logo").first).to_be_visible()
    expect(page.locator("#debts-list .dot")).to_have_count(0)


def test_boutons_des_dettes_entiers(page):
    page.goto(f"{page.adresse}/#comptes")
    expect(page.locator("#debts-list tr").first).to_be_visible()
    cadre = page.locator(".table-scroll", has=page.locator("#debts-list"))
    for largeur in (1440, 1280, 390):
        page.set_viewport_size({"width": largeur, "height": 900})
        assert cadre.evaluate("(e) => e.scrollWidth <= e.clientWidth"), largeur


def test_recherche_de_logos_en_ligne_coupee_puis_activee(page):
    """D-194 : rien n'est coché au départ, et le choix est retenu. Réseau coupé pendant l'essai."""
    page.goto(f"{page.adresse}/#reglages")
    case = page.locator("#logos-online")
    expect(page.locator("body")).to_be_visible()
    expect(case).not_to_be_checked()
    with page.expect_response("**/api/logos/online"):
        case.check()
    page.reload()
    expect(case).to_be_checked()
    with page.expect_response("**/api/logos/online"):
        case.uncheck()
    page.reload()
    page.wait_for_load_state("networkidle")
    expect(case).not_to_be_checked()


def test_logo_choisi_dans_la_fiche(page, tmp_path):
    """D-173 : image réduite par la page, montrée partout après « Enregistrer », puis retirée."""
    fichier = tmp_path / "logo.svg"
    fichier.write_text(
        "<svg xmlns='http://www.w3.org/2000/svg' width='300' height='150'>"
        "<rect width='300' height='150' fill='teal'/></svg>",
        encoding="utf-8",
    )
    page.goto(f"{page.adresse}/#comptes")
    ligne = page.locator("#assets-list tr", has_text="Énergie Bêta")
    expect(ligne.locator(".logo")).to_have_attribute("data-initials", "ÉB")
    ligne.get_by_role("button", name="Modifier").click()
    page.locator("#asset-more summary").click()
    page.locator("#asset-logo-input").set_input_files(fichier)
    expect(page.locator("#asset-logo img")).to_be_visible()
    page.locator("#form-asset button[type=submit]").click()
    expect(ligne.locator(".logo img")).to_have_attribute("src", re.compile("^data:image/png"))
    ligne.get_by_role("button", name="Modifier").click()
    page.locator("#asset-more summary").click()
    page.locator("#asset-logo-none").click()
    page.locator("#form-asset button[type=submit]").click()
    expect(ligne.locator(".logo img")).to_have_count(0)
    assert page.problemes == []


def test_import_d_un_csv_fictif(page):
    """Le fichier fictif contient 1 opération valable, un doublon, une date impossible et des
    actifs inconnus : seule l'opération valable est importée."""
    avant = operations(page)
    page.goto(f"{page.adresse}/#gerer")
    debut = page.locator("#form-import-start")
    debut.locator("select[name=account_id]").select_option(label="CTO démo")
    debut.locator("input[type=file]").set_input_files(CSV)  # l'aperçu s'ouvre seul (D-198)
    expect(page.locator("#dlg-import")).to_be_visible()
    expect(page.locator("#import-summary")).to_contain_text("1 opération à importer")
    page.locator("#import-go").click()
    expect(page.locator("#dlg-import")).to_be_hidden()
    assert operations(page) == avant + 1
    assert page.problemes == []


def test_import_d_un_releve_de_positions(page):
    """Relevé de positions collé (D-165) : reconnu sans colonne Type, date choisie, importé en
    « titres déjà détenus » dans un compte vide."""
    compte = httpx2.post(
        f"{page.adresse}/api/accounts",
        json={"name": "CTO positions", "kind": "cto"},
        headers=entete_acces(),
    )
    assert compte.status_code == 201, compte.text
    avant = operations(page)
    page.goto(f"{page.adresse}/#gerer")
    page.locator("#form-import-start select[name=account_id]").select_option(label="CTO positions")
    page.locator("#import-paste-open").click()
    page.locator("#import-paste").fill("Nom;Quantité;PRU\nETF Monde fictif;4;80,00\nEspèces;;120\n")
    expect(page.locator("#import-kind [data-kind=positions]")).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(page.locator("#import-snapshot")).to_be_visible()
    page.locator("#import-snapshot-date").fill("2026-06-30")
    page.locator("#import-snapshot-date").dispatch_event("change")
    expect(page.locator("#import-rows")).to_contain_text("30/06/2026")
    expect(page.locator("#import-summary")).to_contain_text("1 position à importer")
    page.locator("#import-go").click()
    expect(page.get_by_text("1 position importée.")).to_be_visible()
    assert operations(page) == avant + 1
    assert page.problemes == []


def test_entree_par_le_jeton_de_lancement(navigateur, serveur):
    """D-167 : sans le cookie, la page dit de rouvrir l'app ; un ticket ouvre l'app une fois."""
    ctx = navigateur.new_context(locale="fr-FR")
    try:
        pg = ctx.new_page()
        pg.goto(serveur)
        expect(pg.locator("h1")).to_have_text("Ouvre Patrimoine depuis son icône")
        assert httpx2.get(f"{serveur}/api/operations").status_code == 403
        ticket = httpx2.post(f"{serveur}/api/acces/ticket", headers=entete_acces()).json()["ticket"]
        pg.goto(f"{serveur}/entree?ticket={ticket}")
        assert pg.url == f"{serveur}/"  # ticket retiré de l'adresse
        expect(pg.locator('[data-page="apercu"]')).to_contain_text("€")
        autre = navigateur.new_context(locale="fr-FR").new_page()
        autre.goto(f"{serveur}/entree?ticket={ticket}")  # ticket déjà servi
        expect(autre.locator("h1")).to_have_text("Ouvre Patrimoine depuis son icône")
        autre.context.close()
    finally:
        ctx.close()


def test_reglages_gardes_avec_le_profil_pas_dans_le_navigateur(page):
    """D-183 : un réglage d'avant, resté dans le navigateur, est repris puis retiré ; un montant
    tapé dans Projection revient après rechargement sans jamais y être écrit."""
    versement = page.locator('#form-projection [name="monthly"]')
    stockage = "() => JSON.stringify(localStorage)"
    page.goto(f"{page.adresse}/#projection")
    expect(versement).to_be_visible()
    page.evaluate(
        "localStorage.setItem('patrimoine.exposition', JSON.stringify({ level: 'continent' }));"
        "localStorage.setItem('patrimoine.tri', 'illisible')"
    )
    page.reload()
    expect(versement).to_be_visible()
    assert "continent" in page.evaluate(stockage)  # base forcée : rien n'est repris ni retiré

    def comme_un_profil(route):
        if route.request.method != "GET":
            return route.continue_()
        reponse = route.fetch()
        route.fulfill(response=reponse, json={**reponse.json(), "adopt": True})

    page.route("**/api/preferences", comme_un_profil)
    page.reload()
    expect(versement).to_be_visible()
    page.wait_for_load_state("networkidle")
    retenus = httpx2.get(f"{page.adresse}/api/preferences", headers=entete_acces()).json()["values"]
    assert retenus["exposition"] == {"level": "continent"}
    assert page.evaluate("() => Object.keys(localStorage)") == []

    with page.expect_response(lambda r: r.url.endswith("/api/preferences") and r.status == 204):
        versement.fill("8765")
    page.reload()
    expect(versement).to_have_value("8765")
    assert "8765" not in page.evaluate(stockage)
    assert page.problemes == []


def test_reglage_change_juste_avant_de_recharger(page):
    """L'envoi se termine même si la page se recharge aussitôt."""
    page.goto(f"{page.adresse}/#fiscalite")
    couple = page.locator('#form-av [name="couple"]')
    expect(couple).to_be_visible()
    page.wait_for_load_state("networkidle")
    choix = couple.evaluate("el => [...el.options].map(o => o.value).find(v => v !== el.value)")
    couple.select_option(choix)
    page.reload()
    expect(couple).to_have_value(choix)


def test_le_formulaire_ne_propose_que_le_possible(page):
    """Cas signalé par l'utilisateur (D-189), un ETF acheté sur un livret : le livret n'offre que
    des mouvements d'argent, un PEA que ses actifs possibles, et le serveur refuse le reste."""
    page.goto(f"{page.adresse}/#gerer")
    form = page.locator("#new-operation form")
    comptes = page.evaluate("fetch('/api/accounts').then((r) => r.json())")
    ids = {c["kind"]: str(c["id"]) for c in comptes}
    form.locator("[name=account_id]").select_option(ids["livret"])
    assert form.locator("[name=op_type] option").all_inner_texts() == [
        "Versement (argent déposé)",
        "Retrait (argent retiré)",
        "Frais (droits de garde...)",
    ]
    expect(form.locator("[name=asset_id]")).to_be_hidden()
    form.locator("[name=account_id]").select_option(ids["pea"])
    form.locator("[name=op_type]").select_option("achat")
    classes = page.evaluate(
        """[...document.querySelectorAll("#new-operation [name=asset_id] option")]
        .map((o) => lists.assets.find((a) => String(a.id) === o.value).asset_class)"""
    )
    assert classes and not {"crypto", "fonds_euros", "immobilier"} & set(classes)
    # Sans passer par le formulaire : refusé par le serveur.
    code = page.evaluate(
        """([compte]) => api("/api/operations", { method: "POST", body: JSON.stringify({
          account_id: Number(compte), op_type: "achat", op_date: "2026-11-02",
          quantity: "1", unit_price: "100",
          asset_id: lists.assets.find((a) => a.asset_class === "etf").id,
        }) }).then(() => "accepté", (e) => e.message)""",
        [ids["livret"]],
    )
    assert "un livret ne contient que de l'argent" in code


def test_modifier_garde_l_arrivee_d_un_ancien_transfert(page):
    """Transfert d'avant D-189, vers un compte aujourd'hui exclu : la correction d'une note ne doit
    pas effacer le compte d'arrivée en silence."""
    page.goto(f"{page.adresse}/#gerer")
    expect(page.locator("#new-operation [name=account_id] option").first).to_be_attached()
    garde = page.evaluate(
        """() => {
          const compte = (kind) => lists.accounts.find((a) => a.kind === kind).id;
          const cto = lists.operations.filter((o) => o.account_id === compte("cto"));
          const op = cto.find((o) => o.op_type === "achat");
          openOperationEdit({ ...op, op_type: "transfert_sortant", to_account_id: compte("pea") });
          const form = document.querySelector("#edit-operation form");
          return [form.to_account_id.value, String(compte("pea"))];
        }"""
    )
    assert garde[0] == garde[1]


def test_changer_un_livret_en_pea_ne_perd_pas_son_solde(page):
    """D-191 : refus avec le montant à indiquer, la fenêtre reste ouverte et rien n'est perdu."""
    page.goto(f"{page.adresse}/#gerer")
    expect(page.locator("#new-operation [name=account_id] option").first).to_be_attached()
    page.evaluate("openAccount(lists.accounts.find((a) => a.kind === 'livret'))")
    avant = page.evaluate("lists.accounts.find((a) => a.kind === 'livret').cash")
    dialogue = page.locator("#dlg-account")
    dialogue.locator("[name=kind]").select_option("pea")
    dialogue.locator("button[type=submit]").click()
    expect(page.get_by_text("Remplis « Versements »")).to_be_visible()
    expect(dialogue).to_be_visible()
    livrets = page.evaluate(
        "api('/api/accounts').then((l) => l.filter((a) => a.kind === 'livret').map((a) => a.cash))"
    )
    assert avant in livrets
    page.problemes[:] = [p for p in page.problemes if "status of 422" not in p]


FOCUS_CLAVIER = """() => {
  const defauts = [];
  const vus = [...document.querySelectorAll('button, a.button, a.icon-button, .tabs a')]
    .filter((b) => b.checkVisibility({ visibilityProperty: true }) && !b.disabled);
  const apparence = (b) => {
    const s = getComputedStyle(b);
    return [s.backgroundColor, s.boxShadow, s.textDecorationLine].join('|');
  };
  for (const b of vus) {
    const nom = b.id || b.className || b.textContent.trim().slice(0, 30);
    document.activeElement?.blur();
    const repos = apparence(b);
    b.focus();
    if (!b.matches(':focus-visible')) { defauts.push(`${nom} : focus clavier absent`); continue; }
    const s = getComputedStyle(b);
    const visible = s.outlineStyle !== 'none' && s.outlineColor !== 'rgba(0, 0, 0, 0)';
    if (visible) defauts.push(`${nom} : contour`);
    if (apparence(b) === repos) defauts.push(`${nom} : aucun repère`);
  }
  return { nombre: vus.length, defauts };
}"""


@pytest.mark.parametrize("onglet", ["apercu", "gerer", "reglages"])
def test_bouton_au_clavier_sans_contour(page, onglet):
    """Au clavier, un bouton change de ton, sans contour d'une autre couleur (D-192)."""
    page.emulate_media(reduced_motion="reduce")  # pas de fondu : la couleur finale tout de suite
    page.goto(f"{page.adresse}/#{onglet}")
    expect(page.locator(f'[data-page="{onglet}"]')).to_be_visible()
    page.wait_for_load_state("networkidle")
    page.keyboard.press("Tab")
    bilan = page.evaluate(FOCUS_CLAVIER)
    assert bilan["nombre"] > 10
    assert bilan["defauts"] == []


def test_bouton_supprimer_sans_trait_bleu(page):
    """Le bouton rouge d'une confirmation n'a rien de la couleur d'action, focus compris (D-192)."""
    page.goto(page.adresse)
    page.wait_for_load_state("networkidle")
    page.keyboard.press("Tab")
    page.evaluate("() => { askConfirm('Supprimer cet essai ?'); }")
    bouton = page.locator("#ask-ok")
    expect(bouton).to_be_focused()
    page.wait_for_timeout(300)  # fin du fondu
    ombres = "el => { const o = getComputedStyle(el).boxShadow; el.blur(); return o; }"
    au_clavier = bouton.evaluate(ombres)
    page.wait_for_timeout(300)
    au_repos = bouton.evaluate(ombres)
    bleu = page.evaluate(
        "() => { const e = document.createElement('i'); e.style.color = 'var(--accent)';"
        " document.body.append(e); const c = getComputedStyle(e).color; e.remove(); return c; }"
    )
    assert bleu not in au_clavier
    assert bleu not in au_repos


def test_guide_du_disque_du_systeme_utilise(page):
    """Réglages, Sécurité : seulement l'explication du système utilisé (D-192)."""
    etat = {"platform": "mac", "encrypted": False, "guides": ["mac"]}
    page.route("**/api/security", lambda route: route.fulfill(json=etat))
    page.goto(f"{page.adresse}/#reglages")
    expect(page.locator("#security-disk-state")).to_have_text("FileVault inactif")
    page.locator("#security-disk summary").click()
    guides = page.locator("[data-disk-guide]:visible")
    expect(guides).to_have_count(1)
    expect(guides).to_contain_text("FileVault")


def test_clic_a_cote_ne_ferme_aucune_fenetre(page):
    """Seuls la croix, « Annuler » ou Échap ferment une fenêtre ; Échap ne ferme pas celles qui
    portent `data-hold` (tutoriel, clé de secours) (D-192)."""
    page.goto(page.adresse)
    page.wait_for_load_state("networkidle")
    fenetres = page.locator("dialog").evaluate_all("els => els.map((d) => d.id)")
    assert len(fenetres) > 10
    for nom in fenetres:
        fenetre = page.locator(f"#{nom}")
        fenetre.evaluate("d => d.showModal()")
        page.mouse.click(3, 3)
        assert fenetre.evaluate("d => d.open"), f"{nom} : fermée par un clic à côté"
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        tenue = fenetre.evaluate("d => 'hold' in d.dataset")
        assert fenetre.evaluate("d => d.open") == tenue, nom
        fenetre.evaluate("d => d.close()")
    assert page.locator("dialog[data-hold]").count() == 2


def test_saisie_commencee_pas_perdue(page):
    """D-195 : curseur dans le premier champ ; Échap demande avant de perdre une saisie."""
    page.goto(f"{page.adresse}/#comptes")
    page.locator('[data-add="account"]').click()
    fenetre, nom = page.locator("#dlg-account"), page.locator("#form-account [name=name]")
    expect(nom).to_be_focused()
    page.keyboard.press("Escape")  # rien de saisi : la fenêtre se ferme sans question
    expect(fenetre).to_be_hidden()

    page.locator('[data-add="account"]').click()
    page.keyboard.type("Livret")
    for _ in range(3):  # Échap ouvre la question, puis la referme : la saisie reste
        page.keyboard.press("Escape")
        expect(page.locator("#dlg-ask")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator("#dlg-ask")).to_be_hidden()
    expect(nom).to_have_value("Livret")
    page.locator("#dlg-account button.icon[data-close]").click()
    page.get_by_role("button", name="Abandonner").click()
    expect(fenetre).to_be_hidden()
    assert page.problemes == []


def test_frais_trop_eleves_a_confirmer(page):
    """D-195 : des frais au-delà de 10 % du montant demandent une confirmation."""
    page.goto(f"{page.adresse}/#gerer")
    avant = operations(page)
    form = page.locator("#new-operation form")
    form.locator("[name=quantity]").fill("2")
    form.locator("[name=unit_price]").fill("710")
    form.locator("[name=fees]").fill("200000")
    form.locator("button[type=submit]").click()
    question = page.locator("#dlg-ask")
    expect(question).to_contain_text("plus de 10 % du montant (1 420,00 €)")
    question.get_by_role("button", name="Annuler").click()
    assert operations(page) == avant
    form.locator("[name=fees]").fill("2")
    form.locator("button[type=submit]").click()
    expect(page.locator("#message")).to_contain_text("enregistré")
    assert operations(page) == avant + 1


@pytest.mark.parametrize("largeur", [1280, 1440])
def test_actions_des_listes_dans_leur_carte(page, largeur):
    """D-195 : un nom long se coupe, « Modifier » et « Supprimer » restent visibles."""
    page.set_viewport_size({"width": largeur, "height": 860})
    page.goto(f"{page.adresse}/#comptes")
    for liste in ("#accounts-list", "#assets-list", "#debts-list"):
        expect(page.locator(f"{liste} td.actions").first).to_be_visible()
        assert page.locator(liste).evaluate(
            "e => { const z = e.closest('.table-scroll'); return z.scrollWidth <= z.clientWidth; }"
        ), liste


def test_messages_sous_la_barre(page):
    """D-195 : un message ne couvre jamais les onglets ni les icônes du haut."""
    page.goto(f"{page.adresse}/#apercu")
    page.wait_for_load_state("networkidle")
    page.evaluate("showMessage('Compte créé.')")
    bas = page.locator(".topbar").evaluate("e => e.getBoundingClientRect().bottom")
    assert page.locator("#toasts").evaluate("e => e.getBoundingClientRect().top") >= bas


def test_symbole_crypto_change_en_id_avant_d_enregistrer(page):
    """D-195 : « ETH » tapé dans la fiche n'est jamais enregistré tel quel comme id CoinGecko."""
    choix = {"id": "jeton-fictif", "name": "Jeton fictif", "symbol": "ETH"}

    def reponse(route):
        trouve = "jeton-fictif" in route.request.url
        coin = {"id": "jeton-fictif", "name": "Jeton fictif"} if trouve else None
        route.fulfill(json={"coin": coin, "choices": [] if trouve else [choix]})

    page.route("**/api/coins/info**", reponse)
    envois = []
    page.on("request", lambda r: envois.append(r) if r.method in ("POST", "PATCH") else None)
    page.route("**/api/quote?*", lambda r: r.fulfill(json=COURS))
    page.goto(f"{page.adresse}/#comptes")
    page.wait_for_load_state("networkidle")
    form = ouvrir_fiche(page)
    form.locator("[name=asset_class]").select_option("crypto")
    form.locator("[name=coingecko_id]").fill("ETH")
    form.locator("[name=name]").fill("Mon jeton")
    form.get_by_role("button", name="Enregistrer").click()
    expect(page.locator("#asset-ticker-choices button")).to_have_count(1)
    expect(page.locator("#dlg-asset")).to_be_visible()
    assert not [r for r in envois if r.url.endswith("/api/assets")]
    page.locator("#asset-ticker-choices button").click()
    expect(form.locator("[name=coingecko_id]")).to_have_value("jeton-fictif")
    form.get_by_role("button", name="Enregistrer").click()
    expect(page.locator("#dlg-asset")).to_be_hidden()
    [envoi] = [r for r in envois if r.url.endswith("/api/assets")]
    assert envoi.post_data_json["coingecko_id"] == "jeton-fictif"
