"""Journal de Patrimoine.exe et Patrimoine.app filtré comme le diagnostic (D-167) : une erreur y
est réduite à son type et aux lignes de app/, sans son message ni chemin personnel. Et .env
réservé à son propriétaire."""

import io
import logging
import sys
import traceback
from decimal import Decimal
from pathlib import Path

import pytest

from app import config, console


def _filtre(texte: str, home: str = "/home/marie") -> str:
    sortie = io.StringIO()
    flux = console.LogFilter(sortie, home=home)
    flux.write(texte)
    flux.flush()
    return sortie.getvalue()


def _trace_de(fonction) -> str:
    try:
        fonction()
    except Exception:  # noqa: BLE001
        return traceback.format_exc()
    raise AssertionError("aucune erreur")


def _calcul_qui_echoue():
    from app import portfolio  # une ligne de app/ dans la trace

    montant = Decimal("12345.67")
    raise ValueError(f"Montant refusé pour Livret Marie : {montant} € ({portfolio.__name__})")


def test_trace_reduite_au_type_et_aux_lignes_de_l_app():
    trace = _trace_de(_calcul_qui_echoue)
    assert "12345.67" in trace  # la trace brute cite bien la valeur
    texte = _filtre(trace)
    assert "ValueError" in texte
    assert "tests/test_journal.py" not in texte  # hors de app/ : retiré
    assert "12345" not in texte
    assert "Livret Marie" not in texte
    assert "raise ValueError" not in texte  # lignes de code retirées
    assert "message de l'erreur non recopié" in texte


def test_ligne_de_app_gardee():
    chemin = Path(console.__file__).resolve()
    trace = (
        "Traceback (most recent call last):\n"
        f'  File "{chemin}", line 12, in calcul\n'
        "    total = quantite * prix\n"
        "decimal.InvalidOperation: [<class 'decimal.ConversionSyntax'>]\n"
    )
    texte = _filtre(trace)
    assert "à app/console.py:12 (calcul)" in texte
    assert "decimal.InvalidOperation" in texte
    assert "quantite * prix" not in texte
    assert "ConversionSyntax" not in texte


def test_suite_du_message_retiree():
    """Message sur plusieurs lignes (validation, groupes d'erreurs) : la suite indentée part."""
    trace = (
        "Traceback (most recent call last):\n"
        '  File "/usr/lib/x.py", line 1, in f\n'
        "pydantic_core.ValidationError: 1 validation error for OperationIn\n"
        "  Input should be a valid decimal [type=decimal_type, input_value='9876.5']\n"
        "\n"
        "Patrimoine arrêté.\n"
    )
    texte = _filtre(trace)
    assert "9876" not in texte
    assert "ValidationError" in texte
    assert texte.rstrip().endswith("Patrimoine arrêté.")  # le journal reprend ensuite


def test_erreurs_enchainees():
    def double():
        try:
            raise KeyError("Compte de Paul")
        except KeyError as err:
            raise RuntimeError("Paul : 4 200 €") from err

    texte = _filtre(_trace_de(double))
    assert "KeyError" in texte and "RuntimeError" in texte
    assert "Paul" not in texte and "4 200" not in texte
    assert "direct cause" in texte


def test_groupe_d_erreurs():
    def groupe():
        raise ExceptionGroup("lot", [ValueError("montant 12345,67 BNP"), KeyError("Livret A")])

    texte = _filtre(_trace_de(groupe) + "INFO:     Shutting down\n")
    assert "12345" not in texte and "BNP" not in texte and "Livret A" not in texte
    assert "ValueError" in texte and "KeyError" in texte
    assert texte.rstrip().endswith("INFO:     Shutting down")


def test_message_et_notes_sur_plusieurs_lignes():
    def notee():
        err = ValueError("ligne 1\nCompte PEA 4321,00")
        err.add_note("compte Livret A 9876,54")
        raise err

    texte = _filtre(_trace_de(notee) + "Patrimoine arrêté.\n")
    assert "4321" not in texte and "9876" not in texte and "PEA" not in texte
    assert texte.rstrip().endswith("Patrimoine arrêté.")


def test_dossier_personnel_et_ticket_masques():
    texte = _filtre(
        "Dossier des données (défaut) : /home/marie/.local/share/patrimoine\n"
        "Ouvrir http://localhost:8000/entree?ticket=AbC-123_xyz dans le navigateur.\n"
    )
    assert "/home/marie" not in texte
    assert "~/.local/share/patrimoine" in texte
    assert "AbC-123_xyz" not in texte
    assert "ticket=…" in texte


def test_ecriture_par_morceaux():
    sortie = io.StringIO()
    flux = console.LogFilter(sortie, home="/home/marie")
    for morceau in ("Base ", "utilisée : /home/marie/x.db", " (3 opérations)\nsuite"):
        flux.write(morceau)
    assert sortie.getvalue() == "Base utilisée : ~/x.db (3 opérations)\n"
    flux.close()
    assert sortie.closed


def test_journaux_d_uvicorn(monkeypatch):
    """Erreur dans une route : uvicorn la journalise avec sa trace ; seul le type reste."""
    monkeypatch.setattr(console, "_journal", Path("journal.txt"))
    reglage = console.uvicorn_log_config()
    assert reglage["formatters"]["default"]["()"] == "app.console.JournalFormatter"
    sortie = io.StringIO()
    gestionnaire = logging.StreamHandler(sortie)
    gestionnaire.setFormatter(console.JournalFormatter("%(levelname)s: %(message)s"))
    journal = logging.getLogger("essai.journal")
    journal.addHandler(gestionnaire)
    try:
        _calcul_qui_echoue()
    except ValueError:
        journal.exception("Exception in ASGI application")
    finally:
        journal.removeHandler(gestionnaire)
    texte = sortie.getvalue()
    assert texte.startswith("ERROR: Exception in ASGI application\nValueError")
    assert "12345" not in texte


def test_sans_journal_reglage_ordinaire(monkeypatch):
    from uvicorn.config import LOGGING_CONFIG

    monkeypatch.setattr(console, "_journal", None)
    assert console.uvicorn_log_config() == LOGGING_CONFIG


@pytest.mark.skipif(sys.platform == "win32", reason="droits Unix")
def test_env_reserve_au_proprietaire(tmp_path):
    env = tmp_path / ".env"
    env.write_text("COINGECKO_API_KEY=cle-fictive\n", encoding="utf-8")
    env.chmod(0o644)
    assert config.protect_env_file(env) is True
    assert env.stat().st_mode & 0o777 == 0o600
    assert config.protect_env_file(env) is False  # déjà réservé : rien à faire
    assert config.protect_env_file(tmp_path / "absent") is False
