"""Captures d'écran de l'app sur la démo fictive (D-170), à regarder après un changement de web/.

    uv run --group e2e python scripts/captures.py SUJET ONGLET... [--carte NOM] [--dossier D]

Chaque onglet est pris en clair et en sombre (1 440 px) puis en clair à 390 px. `--carte` ne garde
que la carte `data-card="NOM"`. Les messages flottants sont masqués, sauf avec `--bandeaux`.
Base et dossier des données jetables, réseau coupé (serveur d'essai D-160) : aucune vraie donnée
ne peut apparaître. Les erreurs du navigateur sont listées.
"""

import argparse
import os
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import acces  # noqa: E402
from tests.e2e.serveur import lancer  # noqa: E402

PROJET = Path("/mnt/project-files/captures")  # dossier partagé des fils, absent ailleurs
CHROMIUM = Path("/opt/pw-browsers/chromium")  # navigateur du conteneur cloud
# Par le DOM : la CSP de la page (D-080) refuse une feuille de style ajoutée.
MASQUER = """document.querySelectorAll('#toasts, #update-ask')
    .forEach((e) => e.style.setProperty('display', 'none', 'important'))"""
VARIANTES = [("clair", "light", 1440), ("sombre", "dark", 1440), ("mobile", "light", 390)]


def capturer(args: argparse.Namespace, sortie: Path) -> list[str]:
    problemes = []
    chemin = os.environ.get("PATRIMOINE_CHROMIUM") or (str(CHROMIUM) if CHROMIUM.exists() else None)
    with (
        tempfile.TemporaryDirectory() as tmp,
        lancer(Path(tmp)) as (url, secret, port),
        sync_playwright() as p,
    ):
        navigateur = p.chromium.launch(executable_path=chemin)
        for variante, theme, largeur in VARIANTES:
            ctx = navigateur.new_context(
                viewport={"width": largeur, "height": 900},
                device_scale_factor=2,
                locale="fr-FR",
                color_scheme=theme,  # thème « auto » : la page suit le système
            )
            ctx.add_cookies([{"name": acces.cookie_name(port), "value": secret, "url": url}])
            for onglet in args.onglets:
                page = ctx.new_page()
                ou = f"{onglet} ({variante})"
                page.on("pageerror", lambda e, ou=ou: problemes.append(f"{ou} : {e}"))
                page.on(
                    "console",
                    # 502 : source de prix injoignable, réseau coupé exprès
                    lambda m, ou=ou: (
                        problemes.append(f"{ou} : {m.text}")
                        if m.type == "error" and "status of 502" not in m.text
                        else None
                    ),
                )
                page.goto(f"{url}/#{onglet}")
                page.locator(f'[data-page="{onglet}"]').wait_for()
                page.wait_for_load_state("networkidle")
                if not args.bandeaux:
                    page.evaluate(MASQUER)
                page.wait_for_timeout(500)  # fin de l'animation des graphiques
                fichier = sortie / f"{args.carte or onglet}-{variante}.png"
                if args.carte:
                    page.locator(f'[data-card="{args.carte}"]').screenshot(path=fichier)
                else:
                    page.screenshot(path=fichier, full_page=True)
                print(fichier)
                page.close()
            ctx.close()
        navigateur.close()
    return problemes


def main() -> int:
    parser = argparse.ArgumentParser(description="Captures de la démo fictive")
    parser.add_argument("sujet", help="nom du sous-dossier, ex. retouches-fiscalite")
    parser.add_argument("onglets", nargs="+", help="ancres des onglets, ex. apercu fiscalite")
    parser.add_argument("--carte", help="ne garder que cette carte (data-card), un seul onglet")
    parser.add_argument("--bandeaux", action="store_true", help="garder les messages flottants")
    parser.add_argument("--dossier", type=Path, help="dossier de sortie")
    args = parser.parse_args()
    if args.carte and len(args.onglets) > 1:
        parser.error("--carte demande un seul onglet")
    racine = args.dossier or (PROJET if PROJET.is_dir() else Path(tempfile.gettempdir()))
    sortie = racine / args.sujet
    sortie.mkdir(parents=True, exist_ok=True)
    problemes = capturer(args, sortie)
    print("\n".join(["Erreurs du navigateur :", *problemes]) if problemes else "Aucune erreur")
    return 1 if problemes else 0


if __name__ == "__main__":
    sys.exit(main())
