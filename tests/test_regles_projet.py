"""Règles non négociables du CLAUDE.md vérifiées sur le code lui-même, à chaque PR."""

import ast
import re
import sqlite3
import subprocess
from pathlib import Path

import pytest

from app import db

RACINE = Path(__file__).parent.parent
CODE = sorted((RACINE / "app").rglob("*.py"))
WEB = [p for p in (RACINE / "web").rglob("*") if p.is_file() and "vendor" not in p.parts]
SQL = [RACINE / "app" / "schema.sql", *sorted((RACINE / "app" / "migrations").glob("*.sql"))]


def test_aucun_float_dans_le_code():
    """Règle 7 : montants, prix, quantités et taux en Decimal, jamais en float."""
    trouves = []
    for fichier in CODE:
        for noeud in ast.walk(ast.parse(fichier.read_text(encoding="utf-8"))):
            appel = isinstance(noeud, ast.Call) and getattr(noeud.func, "id", None) == "float"
            litteral = isinstance(noeud, ast.Constant) and isinstance(noeud.value, float)
            if appel or litteral:
                trouves.append(f"{fichier.relative_to(RACINE)}:{noeud.lineno}")
    assert trouves == []


def test_fichiers_texte_lus_en_utf8():
    """Windows lit un fichier texte en cp1252 par défaut : schema.sql, profils.json ou un CSV
    accentué seraient mal lus. Toute lecture ou écriture de texte nomme donc l'encodage (D-118)."""
    oublis = []
    for fichier in [*CODE, *sorted((RACINE / "tests").glob("*.py"))]:
        for noeud in ast.walk(ast.parse(fichier.read_text(encoding="utf-8"))):
            if not isinstance(noeud, ast.Call):
                continue
            nom = getattr(noeud.func, "attr", None) or getattr(noeud.func, "id", None)
            mots = {k.arg for k in noeud.keywords}
            if nom in ("read_text", "write_text"):
                positionnel = len(noeud.args) >= (1 if nom == "read_text" else 2)
                if "encoding" not in mots and not positionnel:
                    oublis.append(f"{fichier.relative_to(RACINE)}:{noeud.lineno}")
            elif nom == "open" and getattr(noeud.func, "value", None) is not None:
                if getattr(noeud.func.value, "id", None) in ("webbrowser", "archive"):
                    continue  # webbrowser.open(url) : pas un fichier ; zip : toujours des octets
                mode = noeud.args[0] if noeud.args else None  # Path.open(mode)
                if not (isinstance(mode, ast.Constant) and "b" in str(mode.value)):
                    if "encoding" not in mots:
                        oublis.append(f"{fichier.relative_to(RACINE)}:{noeud.lineno}")
            elif nom == "open":  # open(chemin, mode)
                mode = noeud.args[1] if len(noeud.args) > 1 else None
                binaire = isinstance(mode, ast.Constant) and "b" in str(mode.value)
                if not binaire and "encoding" not in mots:
                    oublis.append(f"{fichier.relative_to(RACINE)}:{noeud.lineno}")
    assert oublis == []


def test_aucune_colonne_real_en_base():
    """Règle 7 côté SQLite : les nombres sont stockés en TEXT."""
    sans_commentaires = (re.sub(r"--.*", "", f.read_text(encoding="utf-8")) for f in SQL)
    assert not any(
        re.search(r"\b(REAL|FLOAT|DOUBLE)\b", s, re.IGNORECASE) for s in sans_commentaires
    )


def test_le_front_ne_charge_rien_hors_du_poste():
    """Aucun CDN ni requête tierce à l'ouverture de la page (bibliothèques dans web/vendor/)."""
    externes = [
        f"{f.relative_to(RACINE)} : {url}"
        for f in WEB
        for url in re.findall(r"(?:https?:)?//[\w.-]+\.[a-z]{2,}[^\s\"')]*", f.read_text("utf-8"))
        if "w3.org" not in url  # espaces de noms SVG, jamais téléchargés
    ]
    assert externes == []


def test_serveur_lie_a_la_seule_boucle_locale():
    """Règle 6 : uvicorn écoute sur 127.0.0.1, jamais sur toutes les interfaces."""
    from app import launcher

    assert launcher.HOST == "127.0.0.1"
    lancement = (RACINE / "app" / "launcher.py").read_text(encoding="utf-8")
    assert re.findall(r"host=(\w+)", lancement) == ["HOST"]  # uvicorn.Config(host=HOST)
    assert "sock.bind((HOST, port))" in lancement
    sock = launcher.bind_socket(0)  # port 0 : le système en choisit un libre
    try:
        assert sock.getsockname()[0] == "127.0.0.1"
    finally:
        sock.close()
    assert not any("0.0.0.0" in f.read_text(encoding="utf-8") for f in CODE)


def test_telemetrie_de_fastapi_coupee():
    """Règle 2 : la télémétrie native de FastAPI reste éteinte, même avec un fournisseur
    OpenTelemetry branché (D-122). Sinon elle lirait chaque requête et son en-tête traceparent."""
    from fastapi import FastAPI
    from opentelemetry import trace

    from app.main import NO_TELEMETRY, app

    assert {k: app._telemetry[k] for k in NO_TELEMETRY} == NO_TELEMETRY
    assert not app._native_telemetry.enabled()

    class Fournisseur(trace.TracerProvider):  # fictif, comme un SDK installé et configuré
        def get_tracer(self, *args, **kwargs):
            return trace.NoOpTracer()

    # Témoin : avec un fournisseur, FastAPI s'allume par défaut ; nos réglages l'en empêchent.
    assert FastAPI(telemetry={"tracer_provider": Fournisseur()})._native_telemetry.enabled()
    coupee = FastAPI(telemetry={**NO_TELEMETRY, "tracer_provider": Fournisseur()})
    assert not coupee._native_telemetry.enabled()


def test_base_migree_identique_a_une_base_neuve(db_file, tmp_path):
    """Toutes les tables et colonnes d'une base v1 migrée existent dans une base neuve, et
    inversement : schema.sql et les migrations n'ont pas divergé."""

    def structure(chemin):
        conn = sqlite3.connect(chemin)
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        out = {t: {r[1] for r in conn.execute(f"PRAGMA table_info({t})")} for t in tables}
        conn.close()
        return out

    conn = sqlite3.connect(db_file)
    conn.executescript((RACINE / "tests" / "fixtures" / "schema_v1.sql").read_text("utf-8"))
    conn.close()
    db.migrate()
    neuve = tmp_path / "neuve.db"
    db.init_db(neuve)
    assert structure(db_file) == structure(neuve)


def test_fichiers_de_la_page_tous_charges_dans_l_ordre():
    """D-139 : la page est faite de web/app.js puis des fichiers de web/app/, chargés dans l'ordre
    de la liste APP_FILES de web/profiles.js. Un fichier oublié ne serait jamais chargé ; le
    démarrage (premier affichage) doit venir après tous les autres."""
    source = (RACINE / "web" / "profiles.js").read_text(encoding="utf-8")
    liste = re.search(r"const APP_FILES = \[(.*?)\];", source, re.S).group(1)
    charges = re.findall(r'"([^"]+)"', liste)
    sur_disque = {f"app/{p.name}" for p in (RACINE / "web" / "app").glob("*.js")}
    assert charges[0] == "app.js" and charges[-1] == "app/demarrage.js"
    assert len(charges) == len(set(charges))
    assert set(charges[1:]) == sur_disque


# Bases, relevés et secrets : jamais dans le dépôt, public (règles 2, 4 et 5).
FICHIER_INTERDIT = re.compile(
    r"\.(db|sqlite3?|db-wal|db-shm|bak|patrimoine|csv|tsv|xlsx?|ods|ofx|qif|pdf)$|(^|/)\.env(\.|$)",
    re.I,
)
FICHIER_ADMIS = re.compile(r"^tests/fixtures/[\w.-]+$|(^|/)\.env\.example$")
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b")


def iban_valide(texte: str) -> bool:
    """Clé de contrôle d'un IBAN (modulo 97) : écarte ce qui n'en a que l'allure, et les numéros
    inventés faits d'un seul chiffre répété (FR76 0000…)."""
    brut = texte.replace(" ", "")
    if len(set(brut[4:])) == 1:
        return False
    return int("".join(str(int(c, 36)) for c in brut[4:] + brut[:4])) % 97 == 1


def test_infobulles_courtes():
    """Deux ou trois phrases (D-199) : une règle longue va dans un `<details class="note">`."""
    page = (RACINE / "web/index.html").read_text(encoding="utf-8")
    longues = [t for t in re.findall(r'data-tip="([^"]*)"', page) if len(t) > 420]
    assert longues == []


def test_iban_reconnu():
    """IBAN d'exemple public de la norme, coupé ici pour ne pas déclencher le contrôle suivant."""
    exemple = "GB82 WEST 1234 " + "5698 7654 32"
    assert IBAN.fullmatch(exemple) and iban_valide(exemple)
    assert not iban_valide(exemple.replace("82", "83"))


def test_aucune_donnee_reelle_dans_le_depot():
    """Les hooks de .claude/ ne tournent pas dans les fils d'un projet (D-170) : ce contrôle, en CI
    et avant chaque push, refuse une base, un relevé, un .env ou un IBAN parmi les fichiers suivis
    ou sur le point de l'être."""
    try:
        liste = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=RACINE,
            capture_output=True,
            check=True,
        ).stdout.decode("utf-8")
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("pas un dépôt git (archive d'une version)")
    fichiers = [f for f in liste.split("\0") if f and (RACINE / f).is_file()]
    assert fichiers
    interdits = [f for f in fichiers if FICHIER_INTERDIT.search(f) and not FICHIER_ADMIS.search(f)]
    assert interdits == []
    avec_iban = []
    for f in fichiers:
        texte = (RACINE / f).read_bytes().decode("utf-8", errors="ignore")
        if any(iban_valide(m.group()) for m in IBAN.finditer(texte)):
            avec_iban.append(f)  # le nom seul : le message d'échec ne recopie pas l'IBAN
    assert avec_iban == []


WORKFLOWS = sorted((RACINE / ".github" / "workflows").glob("*.yml"))


def _travaux(texte: str) -> list[str]:
    """Blocs « nom: ... » de la section jobs, sans dépendre d'une bibliothèque YAML."""
    corps = texte.split("\njobs:\n", 1)[1]
    return re.split(r"^  (?=[\w-]+:$)", corps, flags=re.MULTILINE)[1:]


def test_aucun_paquet_dans_un_travail_qui_ecrit_dans_le_depot():
    """D-185 : le droit d'écrire vaut pour tout le travail. Rien n'y est installé ni lancé qui
    vienne d'ailleurs que du dépôt ou de GitHub."""
    ecrivent = [t for f in WORKFLOWS for t in _travaux(f.read_text(encoding="utf-8"))
                if re.search(r"^\s+[\w-]+: write\b", t, re.MULTILINE)]  # fmt: skip
    assert len(ecrivent) == 1  # la publication, et elle seule
    for travail in ecrivent:
        lignes = [ligne.split(" # ")[0] for ligne in travail.splitlines()]
        code = "\n".join(ligne for ligne in lignes if not ligne.lstrip().startswith("#"))
        assert not re.search(r"\b(uv|uvx|pip|pipx|npm|npx|setup-uv)\b", code)
        actions = re.findall(r"uses: (\S+)", code)
        assert actions and all(a.startswith("actions/") for a in actions)


def test_outils_de_la_ci_figes():
    """Actions par empreinte (D-121), uv par uv.lock (D-185), et aucun cache pour construire
    ce qui est publié."""
    for fichier in WORKFLOWS:
        texte = fichier.read_text(encoding="utf-8")
        assert "write" not in texte.split("\njobs:\n")[0].split("permissions:")[1]
        for action in re.findall(r"uses: (\S+)", texte):
            assert action.startswith("./") or re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", action)
        etapes = texte.split("astral-sh/setup-uv@")[1:]
        for etape in etapes:
            reglages = etape.split("      - ")[0]
            assert "version-file: uv.lock" in reglages, fichier.name
            if fichier.name in ("release.yml", "exe-windows.yml", "app-macos.yml"):
                assert "enable-cache: false" in reglages, fichier.name
    verrou = (RACINE / "uv.lock").read_text(encoding="utf-8")
    assert '[[package]]\nname = "uv"\n' in verrou
    # Paquets sans version construite : bâtis sur place avec setuptools, figé par pyproject.toml.
    sources = [p for p in verrou.split("[[package]]")[1:] if "registry" in p and "whl" not in p]
    assert [re.search(r'name = "(.+)"', p)[1] for p in sources] == ["proxy-tools"]
    assert 'build-constraints = [{ name = "setuptools", specifier = "==' in verrou
