#!/usr/bin/env bash
# Toutes les vérifications avant de pousser (D-170) : lint, formatage, syntaxe du front, tests.
# Les mêmes que la CI, sortie courte : une ligne par contrôle réussi, le détail des échecs sinon.
#   ./scripts/verifier.sh               sans navigateur
#   ./scripts/verifier.sh --navigateur  avec les essais dans un vrai navigateur (D-160)
set -uo pipefail
cd "$(dirname "$0")/.."
echecs=0

controle() {
  local nom="$1" sortie
  shift
  if sortie=$("$@" 2>&1); then
    echo "OK     $nom : $(tail -n 1 <<<"$sortie")"
  else
    echecs=$((echecs + 1))
    echo "ÉCHEC  $nom"
    tail -n 80 <<<"$sortie"
  fi
}

syntaxe_front() {
  local f code=0
  for f in web/*.js web/app/*.js; do node --check "$f" || code=1; done
  [ "$code" -eq 0 ] && echo "syntaxe correcte"
  return "$code"
}

essais_navigateur() {
  # Chromium déjà installé (conteneur cloud), sinon celui de `playwright install chromium`.
  if [ -z "${PATRIMOINE_CHROMIUM:-}" ] && [ -x /opt/pw-browsers/chromium ]; then
    export PATRIMOINE_CHROMIUM=/opt/pw-browsers/chromium
  fi
  uv run --quiet --group e2e pytest -q -m e2e --tb=short
}

controle "lint" uv run --quiet ruff check .
controle "formatage" uv run --quiet ruff format --check .
controle "front" syntaxe_front
controle "tests" uv run --quiet pytest -q -n auto --tb=short
if [ "${1:-}" = "--navigateur" ]; then controle "navigateur" essais_navigateur; fi

if [ "$echecs" -gt 0 ]; then
  echo "$echecs contrôle(s) en échec"
  exit 1
fi
