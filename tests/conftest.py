from datetime import date
from functools import lru_cache
from pathlib import Path

import httpx2
import pytest

from app import acces, db, demo, main, prices
from app.main import app, http_client

_connect = db.connect


def _connect_sans_attente(*args, **options):
    """Bases jetables : SQLite n'attend pas que le disque ait tout écrit (D-186). Cette attente ne
    protège que d'une coupure de courant et faisait l'essentiel du temps des tests sous Windows.
    L'app, elle, garde le réglage sûr."""
    conn = _connect(*args, **options)
    conn.execute("PRAGMA synchronous = OFF")
    return conn


db.connect = _connect_sans_attente


@pytest.fixture
def db_file(tmp_path, monkeypatch):
    """Base jetable dans un dossier temporaire : les tests ne touchent jamais data/."""
    path = tmp_path / "test.db"
    monkeypatch.setenv("PATRIMOINE_DB", str(path))
    return path


@lru_cache(maxsize=1)
def _octets_demo(jour: date, dossier: Path) -> bytes:
    path = dossier / "demo.db"
    db.init_db(path)
    with db.connection(path) as conn:
        demo.fill_demo(conn)
    return path.read_bytes()


@pytest.fixture(scope="session")
def dossier_demo(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("demo-modele")


@pytest.fixture
def base_demo(db_file, dossier_demo):
    """Base jetable remplie par la démo complète. La démo est fabriquée une fois par processus de
    test, puis recopiée (D-186) ; elle est refaite si le jour change, car elle en dépend."""
    jour = date.today()
    path = dossier_demo / str(jour)
    path.mkdir(exist_ok=True)
    db_file.write_bytes(_octets_demo(jour, path))
    return db_file


def offline(request: httpx2.Request) -> httpx2.Response:
    raise httpx2.ConnectError("réseau coupé pendant les tests", request=request)


def fake_client(handler=offline) -> httpx2.Client:
    """Client HTTP dont les réponses viennent de `handler` : aucune requête ne sort."""
    return httpx2.Client(transport=httpx2.MockTransport(handler))


@pytest.fixture(autouse=True)
def data_dir_jetable(tmp_path_factory, monkeypatch):
    """Dossier des données (D-119) jetable : un test ne lit jamais le vrai dossier de l'app,
    ni ses sauvegardes (qui suivent DATA_DIR), ni l'ancien data/ du code, qu'il recopierait."""
    from app import datadir, profiles

    jetable = tmp_path_factory.mktemp("donnees")
    monkeypatch.setattr(profiles, "DATA_DIR", jetable)
    monkeypatch.setattr(profiles, "DATA_ORIGIN", "par défaut")
    monkeypatch.setattr(datadir, "LEGACY_DIR", tmp_path_factory.mktemp("ancien-data-vide"))
    vrai = datadir.default_dir  # appelé avec un système donné : la vraie règle, testée à part
    monkeypatch.setattr(
        datadir, "default_dir", lambda *a, **k: vrai(*a, **k) if a or k else jetable
    )
    monkeypatch.delenv("PATRIMOINE_DATA_DIR", raising=False)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Coupe le réseau de l'API pour tous les tests ; un test peut fournir son faux serveur."""
    monkeypatch.delenv("PRICE_TTL_MINUTES", raising=False)
    monkeypatch.delenv("COINGECKO_API_KEY", raising=False)
    # Nom de site utilisé par le TestClient de FastAPI, refusé hors des tests (D-039).
    monkeypatch.setattr(main, "ALLOWED_HOSTS", main.ALLOWED_HOSTS | {"testserver"})
    # Jeton de lancement (D-167) : accès ouvert aux TestClient ; tests/test_acces.py le referme.
    acces.disable()
    app.dependency_overrides[http_client] = fake_client
    prices._previous_close.clear()  # mémoire du processus : repartir de zéro à chaque test
    prices._history_checked.clear()
    prices._fx_checked.clear()
    prices._benchmarks.clear()
    prices._coin_history.clear()
    prices._coin_failed.clear()
    prices._inflation.clear()
    yield
    app.dependency_overrides.clear()
