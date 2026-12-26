# Patrimoine

Tableau de bord **local** pour suivre un patrimoine financier (actions/ETF, crypto ; assurance-vie, PER, livrets, immobilier ; valeur saisie à la main pour ce qui n'a pas de cours). Usage personnel, une seule machine.

## Règles non négociables
1. **Lecture seule** : aucun ordre, virement ni appel en écriture vers une banque, un courtier ou une plateforme.
2. **Données locales** : montants et quantités ne quittent jamais la machine (ni GitHub, ni cloud, ni télémétrie, ni logs envoyés ailleurs).
3. **Seules requêtes sortantes** : prix publics par ticker/id, recherche d'un placement par le texte tapé (nom, ISIN ou ticker, chez Yahoo et CoinGecko, D-196), taux de change et indices publics (inflation Eurostat, D-045), taux de dépôt et d'emprunt publics d'Aave par chaîne et jeton (au plus une fois par jour, D-095), logos publics des cryptos chez CoinGecko, par id (une fois par crypto, D-173), logos publics des actions chez Wikimedia, par ISIN (seulement si l'utilisateur l'a activé, jamais pour un compte ni sa banque, D-194), numéro de la dernière version publiée sur GitHub (au plus une fois par jour, seulement si l'utilisateur l'a accepté, D-129), sans montant, quantité ni adresse de portefeuille.
4. **Aucun secret dans le dépôt** : clés dans `.env` (ignoré par git), `.env.example` ne contient que les noms. Jamais d'identifiants bancaires.
5. **Données fictives** dans les tests, exemples et fixtures. Débogage sur `data/demo.db`, jamais sur les vraies bases (dossier des données, D-119).
6. Serveur lié à **`127.0.0.1`** uniquement, et qui ne répond qu'aux noms `localhost` et `127.0.0.1` (D-039) ; l'API refuse les requêtes venues d'un autre site, CSP stricte (D-080) ; page et API réservées à la page ouverte par l'app (jeton de lancement, D-167).
7. **`Decimal`, jamais `float`** pour montants, prix, quantités et taux (stockés en TEXT dans SQLite).

## Stack
Python 3.12, `uv`, FastAPI, SQLite (module standard `sqlite3`, sans ORM), front statique HTML/CSS/JS + Chart.js. Qualité : `pytest`, `ruff`.
Environnement : Windows + WSL 2 (Ubuntu), projet dans `~/patrimoine`, app sur `http://localhost:8000` (port suivant si pris). L'app tourne aussi sans WSL (D-118) : lire et écrire tout texte en `encoding="utf-8"`.

## Commandes
```bash
uv sync                                        # installe l'environnement (.venv)
uv run python -m app                           # Windows/macOS/Linux : sauvegarde, port libre (8000 de préférence), fenêtre d'application sous Windows/macOS sinon navigateur (D-125), ramène l'instance déjà lancée (D-118) ; --navigateur, --sans-navigateur
./scripts/patrimoine.sh                        # idem depuis WSL (Patrimoine.bat : double-clic Windows via WSL ; Patrimoine-sans-WSL.bat : sans WSL)
uv run python -m app.demo                      # crée data/demo.db : démo complète fictive, celle du profil Démo (D-140)
uv run python -m app.demo --grand              # crée data/demo-grand.db : 3 comptes, 30 lignes fictives
PATRIMOINE_DB=data/demo.db uv run python -m app   # même chose sur la base de démo
uv run python -m app.backup                     # sauvegarde la base dans data/sauvegardes/
uv run python -m app.backup --verifier          # relit la dernière copie de chaque base (D-114)
uv run python -m app.migrate                    # sauvegarde puis met à jour le schéma de chaque base (aussi fait au lancement, D-120)
uv run python -m app.profiles [sans-code <id>]  # liste les profils ; retire un code oublié
uv run python -m app.datadir [--choisir DOSSIER] # dossier des données ; copie vérifiée vers un autre (D-119)
uv run python -m app.version [--verifier-etiquette vX.Y.Z]  # version ; contrôle d'une étiquette de release (D-121)
uv run python -m app.diagnostic                 # diagnostic sans montant ni chemin, quand l'app ne démarre pas (D-132)
uv run --group build pyinstaller packaging/patrimoine.spec   # Windows : dist/Patrimoine/Patrimoine.exe, sans console (D-126) ; macOS : dist/Patrimoine.app (D-137)
./scripts/verifier.sh [--navigateur]            # tout vérifier avant de pousser : ruff, syntaxe du front, tests en parallèle ; essais navigateur en plus
uv run pytest tests/test_x.py                   # tests d'un fichier ; toute la suite : uv run pytest -n auto
uv run --group e2e python scripts/captures.py SUJET ONGLET...  # captures de la démo fictive : clair, sombre, 390 px
uv sync --group e2e && uv run playwright install chromium && uv run pytest -m e2e  # essais dans un vrai navigateur (D-160) ; navigateur déjà installé : PATRIMOINE_CHROMIUM=chemin
```

## Où chercher
- `docs/architecture.md` : rôle de chaque fichier et résumé du modèle. Y chercher par `grep -n` avant de toucher une partie inconnue.
- `docs/decisions.md` (≈ 345 Ko) : pourquoi c'est fait ainsi. Jamais en entier : `grep -n "D-0xx"`, puis la zone. Même chose pour `web/app/` (≈ 355 Ko).
- `docs/DESIGN.md` : ce que l'utilisateur attend d'un écran, oui et non. À lire avant tout changement de `web/`.
- `app/schema.sql` : le schéma ; `docs/roadmap.md` : les jalons ; `docs/releases.md` : sortir une version.

## Pièges invisibles dans le code
- **Positions et espèces calculées**, jamais stockées : espèces déduites des opérations pour PEA, AV et PER (D-062), saisies puis prolongées pour les autres comptes (D-075).
- **Divisions d'actions** (D-163) : `repository.list_operations` rend des opérations déjà ajustées ; `as_entered=True` pour l'affichage et l'import. Une opération n'est jamais réécrite.
- **Devises** : `fx_rate` se lit 1 EUR = `rate` devise ; coût et plus-values au taux BCE du jour de chaque opération (D-081).
- **Performance (TWR)** : achats le matin, ventes le soir (D-029, D-081).
- **Achat offert** (`operation.offered`) : ne sort pas des espèces, entre au prix réel comme un apport ; seule la hausse qui suit est un gain (D-076, D-078).
- **Opérations possibles** (D-189) : toute route qui écrit une opération, un compte, un actif ou un achat programmé passe par `coherence.guard(conn)` ; nouvelle classe ou nouveau type de compte : compléter les tables de `app/coherence.py`. Le front lit `account.accepts`, sans liste à lui.
- **Connexions** : `with db.connection() as conn`, jamais `with db.connect()` (D-141) ; attraper `db.Error` / `db.IntegrityError`, pas les erreurs de `sqlite3` seules (D-166).
- **Plusieurs profils** : une mémoire de processus qui décrit une base se range par `db.conn_key(conn)` (D-098).
- **API** : Decimal renvoyés par `plain` ou `money`, jamais `str` (notation scientifique) ; nouvelle route dans le fichier de sa famille de `app/api/`, aucune dans `app/main.py` (D-139).
- **Réglage de la page** (D-183) : `loadPref` / `savePref`, jamais `localStorage` ; nom nouveau dans `preferences.PAGE_KEYS`.
- **Démo** (D-140) : une fonctionnalité nouvelle s'y ajoute, avec une ligne dans `tests/test_demo_complet.py`. Un nouvel onglet s'ajoute à `ONGLETS` (`tests/e2e/`).

## Façon de travailler
- Un sujet = une branche = une PR. Plan validé d'abord pour une architecture, une migration ou une fonctionnalité en plusieurs PR ; sinon, commencer.
- Expliquer en 2-3 phrases chaque notion nouvelle (l'utilisateur apprend).
- Demander avant : push, migration de base, suppression de données, dépendance lourde. Le dépôt est public : ce qui est poussé est publié.
- Les hooks de `.claude/settings.json` (garde-fou des données réelles, ruff) ne tournent pas dans les fils d'un projet claude.ai (D-170). Y respecter soi-même leurs interdits : ne jamais ouvrir une vraie base, une sauvegarde ou `.env`, ni un relevé déposé sans demande de l'utilisateur.
- Décision de conception : à la fin de `docs/decisions.md`, numéro suivant (`grep -n "^## D-" docs/decisions.md | tail -1`).
- Schéma modifié : skill `nouvelle-migration`. Changement visible dans l'app : skill `verify`. Avant de pousser : skill `avant-pr`.
- Sous-agents (`.claude/agents/`, D-084), à appeler sans redemander : `relecteur-calculs` si un calcul financier change ; `gardien-confidentialite` si réseau, import, API ou fixtures changent ; `analyste-import` au début d'un profil de plateforme ; `Explore` pour une recherche large. Ils partent sans le contexte du fil : leur donner fichiers, décision et question précise. Pas de sous-agent pour quelques lectures.

## Vérification
- Pendant le travail : lancer les tests de ce qui change, une fois. À la fin : `./scripts/verifier.sh`, une fois.
- Ne pas relancer un test déjà réussi, ni comparer ancien et nouveau, sauf demande.
- Faire ce qui est demandé. Une autre amélioration repérée se note à la fin, sans la faire. Aligner les éléments semblables lors d'une retouche visuelle fait partie de la demande.
- Changement de `web/` : `scripts/captures.py`, regarder soi-même les images (clair, sombre, 390 px), corriger ; deux passes au plus.
- Calcul financier, migration, chiffrement, confidentialité ou bug difficile à reproduire : vérifier autant que nécessaire.
- Un relecteur (sous-agent ou autre fil) peut se tromper : vérifier sa remarque dans le code avant de la suivre.

## Conventions du front (règles permanentes)
- **Fichiers de la page** (D-139) : `web/app.js` puis `web/app/*.js`, chargés dans l'ordre de `APP_FILES` (`web/profiles.js`). À son chargement, un fichier ne se sert que de ce que les fichiers précédents définissent ; une fonction dont d'autres fichiers ont besoin dès leur chargement va dans `web/app.js` ; tout appel qui lance un chargement de données au démarrage va dans `web/app/demarrage.js`. Nouveau fichier : l'ajouter à `APP_FILES` avant `demarrage.js` (vérifié par `tests/test_regles_projet.py`).
- **Tout tableau est triable par en-tête dès sa création** (demandé trois fois par l'utilisateur) : `<th data-sort="cle"><button class="sort">`, `bindSortable(id, colonnes numériques)` au chargement, puis `fillSortable(id, lignes, versLigne, texteVide)` au rendu (ordre par défaut dans `SORT_DEFAULTS`). Seules exceptions : listes à ordre choisi (Comptes, Actifs de « Gérer ») et formulaires en tableau.
- Toute nouvelle carte d'onglet porte `data-card="nom-stable"` (déplaçable par « Réorganiser », D-070, D-073) ; `class="card half"` pour une demi-largeur.
- Aucune bibliothèque chargée depuis un CDN (copie dans `web/vendor/`), aucune requête tierce à l'ouverture de la page.
- Formulaires d'actif et de compte : un champ propre à certaines classes ou types porte `data-for="etf action ..."` (D-072) ; un champ rempli en base reste visible.
- **Jetons seulement** (D-115, revus en D-133) : dans `web/styles.css`, couleurs, espacements, tailles de texte, rayons et ombres passent par les variables du haut du fichier (fond `--bg`, surfaces `--surface --surface-2 --raised --floating --field`, textes `--text --text-2 --text-3`, `--accent --ok --ko --warn` et leurs mélanges, `--accent-fill --ko-fill` sous du texte blanc, `--s-1` à `--s-7`, `--t-xs` à `--t-3xl`, `--r-xs --r-sm --r-md --radius --r-lg --r-xl`, `--control`) ; aucune valeur en dur, aucun dégradé (sauf les fonds de la page de démarrage, jetons `--fond-*`, et le masque d'opacité de la barre du haut). Choix actif (onglet, segment) : pastille `--inverse` / `--on-inverse`. Boutons : un `<button>` sans classe est une action, bleu plein ; `class="secondary"` (ou `data-cancel`, `data-close`, `.chip`, bouton non-envoi dans un `<form>`) pour ce qui l'accompagne, bleu teinté ; jamais deux boutons pleins côte à côte. Ombres : `--shadow-sm` pour une carte, `--shadow-button` pour un bouton, `--shadow` et `--shadow-lg` pour ce qui flotte. Thème : `:root[data-theme="dark"]`, jamais `prefers-color-scheme` dans la feuille de style. Les `--series-*` sont la palette des graphiques.
- **Textes courts, détail en infobulle** (D-091) : une ligne visible au plus sous un titre ; le complément va dans un bouton `<button type="button" class="tip" data-tip="…" aria-label="Plus d'infos">?</button>` placé juste après le texte qu'il explique (après le libellé d'un champ, après le titre d'une carte), jamais dans un coin. Depuis `app.js` : `makeTip(texte)`. Les longues règles fiscales restent dans un `<details class="note">`. Espacements (padding, margin, gap) par les jetons `--s-*`.
