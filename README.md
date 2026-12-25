# Patrimoine

**Patrimoine est un logiciel libre et gratuit de suivi de patrimoine financier, 100 % local et en
lecture seule** : actions et ETF, crypto, assurance-vie, PER, livrets, immobilier, et tout ce qui
n'a pas de cours public (valeur saisie à la main). Alternative privée aux agrégateurs en ligne :
sans compte, sans abonnement, sans cloud, vos données restent sur votre ordinateur. Pour Windows, macOS et Linux, en français.

![Vue d'ensemble de Patrimoine sur le profil de démonstration (données fictives)](docs/images/apercu.png)
- **Lecture seule** : Patrimoine ne passe aucun ordre et ne se connecte à aucune banque, aucun
  courtier, aucune plateforme. Vous saisissez ou importez (CSV) vos opérations.
- **Local** : une base SQLite dans votre dossier utilisateur. Aucun montant, aucune quantité,
  aucune adresse de portefeuille ne quitte la machine ; l'app n'a ni télémétrie ni statistiques
  d'usage.
- **Code ouvert** : sous licence GNU GPL v3 ou ultérieure. Vous pouvez lire ce que fait l'app.

## Avertissement

**Patrimoine n'est pas un conseil en investissement, ni un conseil fiscal.** Les performances,
impôts, plafonds et projections affichés sont des **estimations** calculées à partir de ce que
vous avez saisi et de cours publics qui peuvent être faux ou en retard. Ils ne remplacent ni vos
relevés, ni votre déclaration de revenus, ni l'avis d'un professionnel. Les repères fiscaux
suivent les règles françaises connues à la date de la version et peuvent devenir faux quand la loi
change.

Le logiciel est fourni **sans aucune garantie** (articles 15 et 16 de la licence) : une erreur de
calcul ou une perte de données reste possible. Les versions 0.x sont jeunes. Gardez des
sauvegardes ailleurs que sur le disque de l'ordinateur.

Un profil peut être **chiffré** (case cochée par défaut à la création, mot de passe de 12 caractères
au moins, clé de secours à noter) : sans le mot de passe ni la clé, son fichier ne se lit pas et
personne ne peut le récupérer. Un profil non chiffré n'a qu'un code facultatif, qui protège de la
curiosité dans l'app, **pas** de la lecture du fichier de la base. Voir « Chiffrement » plus bas.

## Installer sous Windows

1. Sur la page [Releases](../../releases/latest), télécharger `Patrimoine-X.Y.Z-windows.zip`.
2. Facultatif mais conseillé : vérifier l'empreinte du fichier (PowerShell) et la comparer à la
   ligne du même nom dans `SHA256SUMS.txt`.
   ```powershell
   Get-FileHash .\Patrimoine-X.Y.Z-windows.zip -Algorithm SHA256
   ```
3. Clic droit > **Extraire tout**, puis lancer `Patrimoine.exe` dans le dossier extrait.
   Rien à installer, aucun droit d'administrateur.

L'exécutable n'est pas encore signé : Windows peut afficher « Windows a protégé votre ordinateur ».
Cliquer sur **Informations complémentaires** puis **Exécuter quand même**, après avoir vérifié
l'empreinte si vous voulez être sûr du fichier.

**Mettre à jour** : télécharger la nouvelle version, l'extraire, et remplacer l'ancien dossier.
Vos données ne sont jamais dans ce dossier : la nouvelle version les retrouve et, si besoin, met la
base à jour après en avoir fait une copie.

## Installer sur Mac

Pour un Mac à puce Apple (M1 et suivants). Sur un Mac Intel, lancer l'app depuis le code (plus bas).

1. Sur la page [Releases](../../releases/latest), télécharger `Patrimoine-X.Y.Z-macos.dmg`.
2. Facultatif mais conseillé : vérifier l'empreinte dans le Terminal et la comparer à la ligne du
   même nom dans `SHA256SUMS.txt`.
   ```bash
   shasum -a 256 ~/Downloads/Patrimoine-X.Y.Z-macos.dmg
   ```
3. Ouvrir le `.dmg`, puis glisser **Patrimoine** sur le raccourci **Applications**.
4. Lancer Patrimoine depuis Applications (ou le Launchpad).

**Premier lancement.** L'app n'est pas notarisée par Apple (un compte développeur payant serait
nécessaire) : macOS affiche « Patrimoine » n'a pas été ouvert, Apple n'a pas pu vérifier qu'il ne
contient pas de logiciel malveillant.

1. Cliquer sur **Terminé** (pas sur « Placer dans la corbeille »).
2. Menu  > **Réglages Système** > **Confidentialité et sécurité**, descendre jusqu'à la partie
   **Sécurité** : « Patrimoine » a été bloqué… Cliquer sur **Ouvrir quand même**, confirmer avec
   le mot de passe ou Touch ID, puis **Ouvrir quand même** encore une fois.

C'est à faire une seule fois par version. Si vous êtes à l'aise avec le Terminal, cette commande
fait la même chose (elle retire la marque « téléchargé d'Internet » de l'app) :

```bash
xattr -dr com.apple.quarantine /Applications/Patrimoine.app
```

Si l'icône rebondit dans le Dock sans qu'aucune fenêtre ne s'ouvre, l'app n'a pas démarré :
macOS bloque son lancement (vu en remplaçant un ancien build de test, au même numéro de build).
Forcez-la à quitter (clic droit sur l'icône du Dock, **Forcer à quitter**), puis lancez-la une
fois depuis le Terminal ; les lancements suivants par l'icône fonctionnent :

```bash
/Applications/Patrimoine.app/Contents/MacOS/Patrimoine
```

Si macOS dit que l'app est **endommagée**, ne la lancez pas : le fichier a été abîmé ou modifié en
route. Retéléchargez-le et vérifiez son empreinte.

**Quitter** : Cmd+Q, ou fermer la fenêtre. **Mettre à jour** : quitter l'app (Cmd+Q), glisser la
nouvelle version dans Applications et accepter de remplacer l'ancienne ; vos données restent où
elles sont. N'utilisez pas un « désinstalleur » (CCleaner, AppCleaner...) : il effacerait aussi le
dossier de vos données.

## Où sont vos données

| Système | Dossier par défaut |
| --- | --- |
| Windows | `%LOCALAPPDATA%\Patrimoine` |
| macOS | `~/Library/Application Support/Patrimoine` |
| Linux, WSL | `~/.local/share/patrimoine` (ou `$XDG_DATA_HOME/patrimoine`) |

Une base par profil, et une sauvegarde automatique par jour dans `sauvegardes/` (faite au lancement,
revérifiée chaque heure ; gardées 14 jours, puis une par mois sur 12 mois, puis une par an). Ne placez pas ce dossier dans OneDrive ou un autre dossier synchronisé : une base
SQLite copiée pendant l'écriture peut être abîmée. Choisir un autre dossier se fait pour l'instant
depuis le code : `uv run python -m app.datadir --choisir DOSSIER` (copie vérifiée). Sous Linux et macOS,
les fichiers y sont réservés à votre compte ; une clé USB en exFAT ne le permet pas, l'app le signale.

## Chiffrement

- **Le profil** : Réglages, carte Profils (« Chiffrer ce profil » à la création) ou carte Sécurité
  (chiffrer un profil existant, changer le mot de passe, refaire la clé de secours, ne plus
  chiffrer). La base est chiffrée avec SQLCipher (AES-256) ; ses sauvegardes et exports le sont aussi.
- **La clé de secours** (8 groupes de 4 caractères) n'est montrée qu'une fois : imprimez-la ou notez-la
  hors de l'ordinateur. Mot de passe oublié : « Mot de passe oublié ? » sur l'écran d'accueil.
  Sans mot de passe ni clé de secours, les données sont perdues.
- **Les anciennes copies** en clair (sauvegardes d'avant le chiffrement, corbeille, ancien dossier
  `data/`) sont listées dans Réglages, carte Sécurité : rechiffrer ou supprimer, avec votre accord.
  Sur Mac, vérifiez aussi que la sauvegarde Time Machine est chiffrée.
- **Le disque** : chiffrer le profil ne couvre pas les fichiers supprimés, la mémoire d'échange, la
  veille prolongée ni les relevés téléchargés. Activez le chiffrement du disque : FileVault sur Mac
  (Réglages Système, Confidentialité et sécurité), « Chiffrement de l'appareil » ou BitLocker sous
  Windows (Paramètres, Confidentialité et sécurité ; BitLocker demande Windows Pro), LUKS sous Linux.
  Gardez la clé de récupération du disque hors de l'ordinateur. L'app lit l'état de FileVault sur
  Mac ; sous Windows elle ne peut pas le lire (droits d'administrateur) : vérifiez-le vous-même.

## Ce qui sort de votre machine

Seulement des demandes publiques, sans montant ni quantité :

- cours de bourse, dividendes et divisions publiés, et clôtures quotidiennes des cryptos, par ticker (Yahoo Finance) ; cours du
  jour des cryptos par identifiant (CoinGecko) ;
- quand vous ajoutez un placement, le texte que vous tapez (nom, ticker ou ISIN), à Yahoo Finance et
  à CoinGecko ; un texte qui ressemble à un IBAN, à une adresse de portefeuille ou à un montant est refusé avant l'envoi ;
- quand vous choisissez un placement ou saisissez son ticker, son ISIN ou son identifiant,
  et quand vous ouvrez la fiche d'une crypto suivie, sa fiche publique (Yahoo Finance : le ticker, ou l'ISIN puis le nom public du titre trouvé ;
  CoinGecko : l'identifiant ou le symbole de la crypto) ;
- le logo de vos cryptos, demandé à l'ouverture de la page ou après un ajout, une seule fois chacune
  (CoinGecko : leurs identifiants, ensemble), puis gardé dans votre base ;
- si vous l'activez (Réglages, Logos ; coupé au départ), le logo des actions que l'app ne connaît
  pas : leurs ISIN, ensemble, à Wikidata, puis le nom public de chaque image à Wikimedia Commons.
  Jamais pour un compte ni sa banque ;
- taux de change de la BCE (Frankfurter) ;
- indice des prix Eurostat, pour la courbe de l'inflation ;
- taux de dépôt et d'emprunt publics d'Aave, si vous suivez une ligne Aave (une fois par jour) ;
- si vous l'acceptez (question au premier lancement, modifiable dans Réglages), le numéro de la
  dernière version de Patrimoine publiée sur GitHub, une fois par jour. L'app prévient seulement :
  elle ne télécharge ni n'installe rien.

Ces services voient votre adresse IP et le titre demandé, comme pour toute visite de leur site.
Dans l'app, Réglages (roue dentée) > Aide > « Ce qui sort de cet ordinateur » reprend cette liste
avec le nombre de requêtes depuis le lancement ; toute autre adresse est bloquée par l'app.
L'app n'écoute que sur `127.0.0.1` : elle n'est pas joignable depuis un autre appareil. Sur cet
ordinateur, seule la fenêtre (ou l'onglet) qu'elle ouvre elle-même peut lire vos données : une
autre session ou un autre programme reçoit un refus. Un onglet resté ouvert après une relance
affiche « Ouvre Patrimoine depuis son icône » : relancez Patrimoine.

Hors de la portée de l'app, sans aucun montant : le moteur de la fenêtre (WebView2 sous Windows)
envoie sa propre télémétrie selon le réglage « Diagnostics » de Windows, et Windows le met à jour.

## Depuis le code (Windows, macOS, Linux)

Prérequis : [uv](https://docs.astral.sh/uv/) (installe Python 3.12 tout seul).

```bash
git clone https://github.com/MatWin7/Patrimoine.git
cd Patrimoine
uv sync                   # environnement et dépendances dans .venv
uv run python -m app      # fenêtre sous Windows et macOS, navigateur sous Linux ; --navigateur pour forcer le navigateur
```

Réglages facultatifs (cache des prix, sauvegardes gardées, verrouillage des profils, copie des
sauvegardes sur un autre disque, clé CoinGecko) : page **Réglages** (roue dentée), carte Général. Un
fichier `.env` (modèle : `.env.example`) reste possible et passe avant la carte.

### Essayer sans ses données

```bash
uv run python -m app.demo                         # data/demo.db, données fictives
PATRIMOINE_DB=data/demo.db uv run python -m app
```

Au premier lancement, « Explorer avec la démo » ouvre un profil Démo ; on peut aussi l'ajouter
dans Réglages > Profils.

## Développement

```bash
uv run pytest                                  # tests (données fictives, sans réseau)
uv run ruff check . && uv run ruff format .    # lint et formatage
```

La CI relance tests et lint sous Linux, Windows et macOS à chaque PR. Architecture et règles du
code : [`CLAUDE.md`](CLAUDE.md). Décisions et leurs raisons : [`docs/decisions.md`](docs/decisions.md).
Sortir une version : [`docs/releases.md`](docs/releases.md). Changements : [`CHANGELOG.md`](CHANGELOG.md).

Les tests, exemples et fixtures ne contiennent que des données fictives. Une contribution ne doit
jamais contenir un vrai relevé, même partiel.

## Signaler un problème

Dans l'app : Réglages (roue dentée) > Aide > **Copier le diagnostic**, puis
[ouvrir un signalement](../../issues/new/choose) et coller le texte. Le diagnostic dit quelle
version tourne sur quel système et quelles erreurs sont survenues, sans aucun montant, nom, ticker
ni chemin ; il s'affiche avant d'être copié. Si l'app ne démarre pas :
`uv run python -m app.diagnostic` depuis le code, sinon la version et le message affiché.

Une issue est publique : jamais de relevé, de base ni de capture de vos vraies données (le profil
Démo suffit pour une capture).

Une **faille de sécurité** se signale en privé : voir [`SECURITY.md`](SECURITY.md).

## Licence

Copyright © 2026 les auteurs de Patrimoine.

Patrimoine est un logiciel libre : GNU General Public License, version 3 ou (à votre choix) toute
version ultérieure. Texte complet : [`LICENSE`](LICENSE).

Composants d'autres auteurs, chacun sous sa licence :

- `web/vendor/` : Chart.js et chartjs-chart-treemap (MIT), police Inter (SIL Open Font License),
  licences à côté des fichiers ;
- bibliothèques Python (FastAPI, Starlette, uvicorn, httpx2, pydantic, pywebview...) : licences
  MIT, BSD, Apache 2.0 ou PSF ; `Patrimoine.exe` et `Patrimoine.app` les livrent dans `LICENCES-TIERCES.txt`
  (`uv run python packaging/licences.py` pour la liste depuis le code) ;
- `app/marques/` : logos de sociétés, d'émetteurs de fonds et d'établissements, tirés de Wikimedia
  Commons (domaine public, Creative Commons ou Apache 2.0) ; source et licence de chacun dans
  [`SOURCES.md`](app/marques/SOURCES.md).

Ces logos restent des **marques de leurs propriétaires**. Ils servent seulement à reconnaître un
titre ou un compte : ces sociétés n'ont aucun lien avec Patrimoine et ne le recommandent pas. Une
société qui veut faire retirer le sien peut ouvrir une « issue » sur GitHub.
