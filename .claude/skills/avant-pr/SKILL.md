---
name: avant-pr
description: Vérifications à faire avant de pousser une branche ou d'ouvrir une PR sur Patrimoine (tests, lint, règles du front, décisions, confidentialité). À suivre avant tout push et toute PR.
---

# Avant de pousser ou d'ouvrir la PR

Passer chaque point et dire à l'utilisateur ceux qui ne sont pas remplis.

1. **Base** : la branche part du dernier `main` (`git fetch origin main` puis rebase si besoin, en
   gardant les textes que l'utilisateur a modifiés à la main en cas de conflit).
2. **Qualité** : `./scripts/verifier.sh`, une fois (`--navigateur` si `web/` change). Déjà réussi et rien
   n'a changé depuis : ne pas relancer.
   Changement de `web/` ou d'une route : skill `verify` suivi, le geste refait dans l'app.
3. **Front** (si `web/` change) :
   - tout nouveau tableau triable (`data-sort`, `bindSortable`, `fillSortable`, `SORT_DEFAULTS`) ;
   - toute nouvelle carte avec `data-card="nom-stable"` ;
   - aucune URL externe, aucune bibliothèque hors `web/vendor/` ;
   - captures de `scripts/captures.py` regardées une à une (clair, sombre, 390 px) et comparées à
     `docs/DESIGN.md`.
4. **Confidentialité** : `git diff origin/main --stat` puis relire le diff ; aucun montant,
   ISIN de position ou nom de compte réel de l'utilisateur, captures faites sur la démo.
5. **Bugs** : `/code-review medium` sur le diff si `app/`, `web/`, `scripts/` ou `packaging/` changent,
   une fois, après les tests. Vérifier chaque remarque dans le code avant de la suivre ; corriger ce
   qui est vrai, relancer seulement les tests touchés. Pas de second passage, sauf gros correctif.
6. **Sécurité** : `/security-review` sur le diff si la PR touche `app/main.py`, `app/api/`, `app/importers/`,
   `app/providers/` ou une route qui écrit ou supprime.
   Relecture indépendante : sous-agent `relecteur-calculs` si `app/portfolio.py`, `analytics.py`,
   `income.py`, `tax.py`, `rebalance.py`, `reconcile.py` ou `app/importers/` changent ;
   `gardien-confidentialite` si réseau, import, routes API, `web/` ou `tests/fixtures/` changent.
7. **Documentation** : une décision `D-0xx` dans `docs/decisions.md` (numéro suivant :
   `grep -n "^## D-" docs/decisions.md | tail -1`, ajout en fin de fichier) ; `docs/architecture.md`
   à jour si un fichier ou le modèle change, `CLAUDE.md` si une règle, un piège ou une commande
   change ; `docs/roadmap.md` si un jalon avance.
   Changement visible pour l'utilisateur : une ligne sous `## Non publié` de `CHANGELOG.md` (D-121).
8. **Migration** : si `app/schema.sql` change, la skill `nouvelle-migration` a été suivie.
9. **Feu vert** : ne pousser et n'ouvrir la PR qu'après l'accord de l'utilisateur, vers `main`.
