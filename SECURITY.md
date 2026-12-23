# Sécurité

Patrimoine garde des données financières personnelles : une faille compte plus qu'une nouveauté.

## Signaler une faille

Utilisez le **signalement privé** de GitHub : onglet **Security** du dépôt, puis
**Report a vulnerability**. N'ouvrez pas d'issue publique et ne joignez jamais de vraies données
(relevé, base, capture avec des montants) : une base de démo (`uv run python -m app.demo`) suffit à
reproduire.

Décrivez ce qui est touché (version, système : Réglages > « Copier le diagnostic » les donne, sans
aucune donnée personnelle), comment le reproduire et ce qu'un attaquant pourrait obtenir. Vous
recevrez une réponse dès que possible ; c'est un projet tenu sur du temps libre, sans délai
garanti.

## Ce que l'app promet

- Lecture seule : aucun ordre, virement ni appel en écriture vers une banque, un courtier ou une
  plateforme.
- Aucun montant, aucune quantité, aucune adresse de portefeuille envoyés sur le réseau ; seules
  sorties : cours, taux et indices publics, et, si vous l'acceptez, le numéro de la dernière
  version publiée (voir le README).
- L'app ne se met jamais à jour toute seule : elle prévient qu'une version existe, vous la
  téléchargez et vérifiez son empreinte vous-même.
- Serveur lié à `127.0.0.1`, qui ne répond qu'aux noms `localhost` et `127.0.0.1` ; l'API refuse
  les requêtes venues d'un autre site ; politique de sécurité du contenu (CSP) stricte ; seule
  la page ouverte par l'app (jeton tiré à chaque lancement) lit les données, pas une autre
  session de l'ordinateur (limites ci-dessous).

Tout écart à ces règles est une faille, à signaler comme ci-dessus.

## Limites connues

- Un profil n'est chiffré que si vous choisissez « Chiffrer ce profil ». Sans chiffrement,
  quiconque lit vos fichiers lit vos données : le code d'un profil n'est qu'un anti-curiosité dans
  l'app.
- Un administrateur de l'ordinateur, ou un programme lancé dans votre propre session, peut lire ce
  que vous lisez : aucune app ne protège contre cela.
- Quand l'app s'ouvre dans le navigateur (Linux, WSL, `--navigateur`, ou fenêtre impossible), les cookies de `localhost`
  sont communs à tous les ports : n'ouvrez pas dans ce navigateur l'adresse locale d'un programme
  en qui vous n'avez pas confiance. La fenêtre de l'app n'est pas concernée.
- Sous Windows, le moteur de la fenêtre (WebView2, de Microsoft) a sa propre télémétrie, réglée par
  les « Diagnostics » de Windows ; elle ne contient aucune donnée de l'app. SmartScreen y est coupé.
- `Patrimoine.exe` n'est pas encore signé : vérifiez l'empreinte SHA-256 publiée avec chaque
  release.

Seule la dernière version reçoit des correctifs.
