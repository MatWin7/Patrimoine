---
name: verify
description: Vérifier un changement de Patrimoine dans l'app elle-même (démo fictive, vrai navigateur), pas seulement par les tests. À suivre avant de valider un changement de web/ ou d'une route de l'API.
---

# Voir le changement marcher dans l'app

Les tests disent que le code fait ce qu'on a écrit. Ici, on vérifie que l'écran fait ce que
l'utilisateur a demandé. Rien à faire si seuls des textes de `docs/`, des tests ou la CI changent.

**Démo fictive seulement** : jamais une vraie base, une sauvegarde ni un relevé. Le serveur d'essai
(`tests/e2e/serveur.py`) crée une démo jetable et coupe le réseau.

1. **Dire ce qui doit se voir**, en une phrase, avant de regarder : « après X, l'écran montre Y ».
2. **Refaire le geste de l'utilisateur** : cliquer, saisir, trier, recharger. Une page juste ouverte
   ne prouve pas qu'un bouton marche. Adapter cet exemple, sans le garder dans le dépôt :

   ```bash
   PATRIMOINE_CHROMIUM=/opt/pw-browsers/chromium uv run --group e2e python - <<'PY'
   import os, tempfile
   from pathlib import Path
   from playwright.sync_api import sync_playwright
   from app import acces
   from tests.e2e.serveur import lancer

   with tempfile.TemporaryDirectory() as tmp, lancer(Path(tmp)) as (url, secret, port), sync_playwright() as p:
       nav = p.chromium.launch(executable_path=os.environ.get("PATRIMOINE_CHROMIUM"))
       ctx = nav.new_context(viewport={"width": 1440, "height": 900}, locale="fr-FR")
       ctx.add_cookies([{"name": acces.cookie_name(port), "value": secret, "url": url}])
       page = ctx.new_page()
       page.on("pageerror", lambda e: print("ERREUR", e))
       page.goto(f"{url}/#revenus")  # l'onglet touché
       page.locator("#dividends-table th[data-sort=asset] button").click()  # le geste
       print(page.locator("#dividends-table tbody tr").all_inner_texts())  # ce qui doit se voir
       page.screenshot(path="/tmp/verify.png")
       nav.close()
   PY
   ```

   Hors du conteneur cloud, retirer `PATRIMOINE_CHROMIUM=…` (Chromium de Playwright).
3. **Regarder l'écran** si `web/` change :
   `uv run --group e2e python scripts/captures.py SUJET ONGLET...`, puis ouvrir chaque image (clair,
   sombre, 390 px) et la comparer à la demande et à `docs/DESIGN.md`. Corriger soi-même ; deux
   passes au plus.
4. **Essayer un cas limite** que la demande ne cite pas : liste vide, nom très long, valeur
   négative, deux comptes pour le même actif.
5. **Garder ce qui compte** : un geste important, ou un défaut trouvé ici, devient un essai dans
   `tests/e2e/`.

**Dire à l'utilisateur** ce qui a été vu à l'écran, et ce qui n'a pas pu l'être : la fenêtre de
Windows et de Mac, et les vrais cours, puisque le réseau est coupé.

La suite de tests (`./scripts/verifier.sh`) reste à part : une fois, à la fin (skill `avant-pr`).
