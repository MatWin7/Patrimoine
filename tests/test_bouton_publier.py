"""Bouton « Run workflow » de la publication (D-187) : le script du workflow, lancé pour de vrai
dans un dépôt jetable. Rien n'est publié : l'étape s'arrête au choix de l'étiquette."""

import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from app import version

RACINE = Path(__file__).parent.parent
WORKFLOW = (RACINE / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
ETIQUETTE = f"v{version.__version__}"


def _script(etape: str) -> str:
    bloc = WORKFLOW.split(f"- name: {etape}\n")[1].split("run: |\n")[1]
    return textwrap.dedent(re.match(r"(?: {10}.*\n|\n)+", bloc)[0])


@pytest.fixture
def lancer(tmp_path):
    if sys.platform == "win32":
        pytest.skip("script lancé sous Linux par GitHub")

    def git(*args):
        qui = ("-c", "user.name=Essai", "-c", "user.email=essai@exemple.invalid")
        subprocess.run(["git", *qui, *args], cwd=tmp_path, check=True, capture_output=True)

    (tmp_path / "app").mkdir()
    shutil.copy(RACINE / "app" / "version.py", tmp_path / "app")
    shutil.copy(RACINE / "CHANGELOG.md", tmp_path)
    git("init", "-q")
    git("add", ".")
    git("commit", "-q", "-m", "essai")
    git("remote", "add", "origin", str(tmp_path))

    def executer(evenement, ref, deja=None):
        if deja:
            git("tag", deja)
        sortie = tmp_path / "sortie"
        sortie.write_text("", encoding="utf-8")
        env = os.environ | {"GITHUB_EVENT_NAME": evenement, "GITHUB_REF": ref,
                            "GITHUB_REF_NAME": ref.split("/", 2)[2],
                            "GITHUB_OUTPUT": str(sortie)}  # fmt: skip
        fait = subprocess.run(
            ["bash", "-e", "-c", _script("Choisir l'étiquette")],
            cwd=tmp_path, env=env, check=False, capture_output=True, encoding="utf-8",
        )  # fmt: skip
        return fait.returncode, sortie.read_text(encoding="utf-8"), fait.stdout + fait.stderr

    return executer


def test_le_bouton_tire_l_etiquette_du_code(lancer):
    assert lancer("workflow_dispatch", "refs/heads/main")[:2] == (0, f"tag={ETIQUETTE}\n")


def test_le_bouton_refuse_une_autre_branche(lancer):
    code, sortie, message = lancer("workflow_dispatch", "refs/heads/essai")
    assert (code, sortie) == (1, "") and "que depuis main" in message


def test_le_bouton_refuse_une_version_deja_etiquetee(lancer):
    code, sortie, message = lancer("workflow_dispatch", "refs/heads/main", deja=ETIQUETTE)
    assert (code, sortie) == (1, "") and "existe déjà" in message


def test_une_etiquette_poussee_marche_toujours(lancer):
    assert lancer("push", f"refs/tags/{ETIQUETTE}", deja=ETIQUETTE)[:2] == (
        0, f"tag={ETIQUETTE}\n")  # fmt: skip


def test_une_etiquette_qui_ne_correspond_pas_au_code_est_refusee(lancer):
    assert lancer("push", "refs/tags/v99.0.0")[:2] == (1, "")


def test_l_etiquette_du_bouton_vise_le_commit_controle():
    publier = _script("Publier la release")
    assert '--target "$GITHUB_SHA"' in publier and "--verify-tag" in publier
    assert "github.ref_name" not in WORKFLOW  # une seule source : l'étiquette contrôlée
