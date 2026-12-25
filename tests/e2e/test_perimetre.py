"""Financier, Brut ou Net (D-197) : un seul choix pour le grand chiffre, la courbe, les onglets."""

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect
pytestmark = pytest.mark.e2e


@pytest.fixture
def apercu(page):
    page.goto(f"{page.adresse}/#apercu")
    page.wait_for_load_state("networkidle")
    yield page
    # La base sert à tous les essais : le choix gardé revient à celui de départ.
    page.goto(f"{page.adresse}/#apercu")
    page.locator('#total-scope [data-scope="financier"]').click()
    page.wait_for_load_state("networkidle")


def legende(page):
    return page.evaluate("charts['chart-history']?.data.datasets.map((d) => d.label).join()")


def test_un_choix_pour_tous_les_onglets(apercu):
    page = apercu
    tuiles = page.locator("#proj-kpis .kpi")
    for choix in ("net", "brut", "financier"):
        page.locator(f'#total-scope [data-scope="{choix}"]').click()
        expect(page.locator("#total-label")).to_have_text(f"Patrimoine {choix}")
        courbe = "Titres moins dettes" if choix == "net" else "Valeur des titres"
        page.wait_for_function(
            "(l) => charts['chart-history']?.data.datasets[0].label === l", arg=courbe
        )
        assert ("Argent net placé" in legende(page)) == (choix != "net")
        expect(page.locator("#inflation-label")).to_be_visible(visible=choix != "net")
        total = page.locator("#total-value").inner_text()
        page.locator('#tabs [data-tab="projection"]').click()
        expect(tuiles.first).to_contain_text(total)  # Projection part du même chiffre
        expect(tuiles.first).to_contain_text(f"patrimoine {choix} aujourd'hui")
        page.locator('#tabs [data-tab="apercu"]').click()
    # Le choix se change aussi depuis Projection, sans repasser par Vue d'ensemble.
    page.locator('#tabs [data-tab="projection"]').click()
    page.locator('[data-page="projection"] [data-scope="net"]').click()
    expect(tuiles.first).to_contain_text("patrimoine net aujourd'hui")
    assert page.problemes == []


def test_performance_change_le_choix_partout(apercu):
    page = apercu

    def titres(choix):  # valeur des titres affichée en haut, une fois le choix appliqué
        page.locator(f'#total-scope [data-scope="{choix}"]').click()
        expect(page.locator("#total-label")).to_have_text(f"Patrimoine {choix}")
        return page.locator("#kpis .kpi", has_text="Titres").locator("dd").inner_text()

    financier, net = titres("financier"), titres("net")
    assert financier != net
    page.locator('#tabs [data-tab="performance"]').click()
    carte = page.locator("#perf-card")
    # Une dette ne change pas la performance : pas de « Net », les lignes sont celles du brut.
    expect(carte.locator("[data-scope]")).to_have_text(["Financier", "Brut"])
    expect(carte.locator('[data-scope="brut"]')).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#perf-kpis .kpi")).to_have_count(6)
    gain = page.locator("#perf-kpis .kpi").first
    expect(gain).to_contain_text(f"à {net}")
    carte.locator('[data-scope="financier"]').click()
    expect(gain).to_contain_text(f"à {financier}")
    carte.get_by_text("Plus de chiffres").click()
    expect(page.locator("#perf-more-kpis")).to_contain_text("Meilleure période")
    page.locator('#tabs [data-tab="apercu"]').click()
    expect(page.locator("#total-label")).to_have_text("Patrimoine financier")
    assert page.problemes == []


@pytest.mark.parametrize("largeur", [1000, 1280, 1366, 1440])
def test_aucune_tuile_seule_sur_sa_ligne(apercu, largeur):
    apercu.set_viewport_size({"width": largeur, "height": 900})
    lignes = apercu.evaluate(
        """() => Object.values(Object.groupBy(document.querySelectorAll('#kpis .kpi'),
            (e) => Math.round(e.getBoundingClientRect().top))).map((l) => l.length)"""
    )
    assert 1 not in lignes and len(set(lignes)) == 1, lignes
