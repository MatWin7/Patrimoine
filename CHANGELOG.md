# Journal des changements

Les changements visibles de Patrimoine, version par version (D-121). Numéros en version
sémantique `majeur.mineur.correctif` : correctif pour une réparation, mineur pour une nouveauté,
majeur pour un changement qui casse quelque chose. 0.x tant que l'app n'est pas publiée.

Chaque PR qui change ce que voit l'utilisateur ajoute une ligne sous « Non publié ». Pour sortir
une version, ce titre devient `## X.Y.Z` (voir `docs/releases.md`) ; le texte de la section devient
la page de la release sur GitHub.

## Non publié

### Application

- Finitions : textes, liens et boutons plus contrastés, en clair comme en sombre ; un seul bouton plein par groupe ; prix, quantités et gains écrits partout de la même façon, le nombre exact au survol (D-199).
- Crypto : déposer, retirer, emprunter et vérifier s'ouvrent dans une fenêtre, qui garde ta saisie en cas d'erreur (D-199).
- Pendant le premier chargement d'un onglet, des blocs gris tiennent la place des chiffres. La liste des actifs remplit sa carte (D-199).
- Copie sur un autre disque : un bouton « Choisir un dossier » dans l'app Windows et Mac. Clé de secours en groupes numérotés. Supprimer une opération dit laquelle. Explications raccourcies (D-199).
- Gérer se lit en deux vues, avec un sélecteur en haut : « Opérations » (saisir, importer, achats programmés) et « Comptes et actifs » (comptes, dettes, actifs, divisions) (D-198).
- L'app n'affiche que ce qui te concerne : pas de carte PER sans PER, pas d'onglet Crypto sans crypto, ni Dettes ni Divisions d'actions tant qu'il n'y en a pas. Une ligne en bas de Fiscalité nomme les enveloppes absentes ; « Ajouter une dette » et « Ajouter une division d'actions » restent dans « Comptes et actifs » (D-198).
- Santé des données : un bouton ouvre directement l'opération, l'actif ou le compte à corriger. « Sans catégorie » n'y figure plus (D-198).
- Alerte du jour : un seuil à part pour les cryptos, 8 % au départ, réglable ; 2 % pour la bourse et le total (D-198).
- Importer un relevé : choisir le fichier ouvre l'aperçu, sans « Lire le fichier » (D-198).
- Réglages regroupés : verrouillage et sauvegardes dans Sécurité ; cache des prix, clé CoinGecko et inflation repliés dans Avancé. L'avis sur les nouvelles versions attend la fin du tutoriel (D-198).
- Revenus : « Par ligne » et le calendrier des dividendes dans une seule carte, les frais dans la leur. Allocation cible : « À acheter » seulement avec un versement saisi. Listes de suivi en bas de Visualisations. Livret : son solde, sans colonnes vides (D-198).
- Financier, Brut ou Net : ton choix de Vue d'ensemble vaut maintenant aussi pour la courbe Évolution, Performance, la comparaison, le calendrier et Projection, qui partent tous du même chiffre ; tu peux le changer depuis ces onglets. En Net, la courbe montre tes titres moins tes dettes, jour par jour. Par défaut (Financier), l'immobilier ne compte donc plus dans ta performance ni dans ta projection : « Brut » le remet (D-197).
- Performance : six chiffres en tête, les autres sous « Plus de chiffres ». Vue d'ensemble : plus de tuile seule sur sa ligne (D-197).
- Ajouter un placement en une seule fenêtre : tape un nom (« msci world », « air liquide », « bitcoin »), un ticker ou un code ISIN, choisis dans la liste, puis donne le compte, la quantité et ton prix de revient. Un fonds euros, une SCPI ou un bien immobilier s'ajoute dans le même écran, avec sa valeur et le montant investi. Le prix de revient d'un titre en dollars peut se donner en euros. Le tutoriel ouvre directement cette fenêtre. Le texte tapé part chez Yahoo et CoinGecko, jamais un montant ; un IBAN ou une adresse de portefeuille est refusé (D-196).
- Fiche d'un actif : les champs rarement utiles sont repliés sous « Plus de détails » ; « Remplir » et « Tester le cours » disparaissent, la recherche se fait seule et « Réessayer » n'apparaît qu'après un échec. « Annuler » dans toutes les fenêtres de saisie, et les longues explications passent dans les « ? » (D-196).
- Logos fournis avec l'app pour les grandes actions (reconnues par leur ISIN ou leur ticker), les émetteurs d'ETF et les banques, courtiers, assureurs et plateformes crypto : ils s'affichent sans rien demander en ligne. Les comptes et les dettes ont maintenant leur logo, comme les actifs ; sans logo connu, les initiales (D-193).
- Réglages, Logos : « Chercher en ligne les logos manquants », coupé au départ. Le logo d'une action que l'app ne connaît pas est cherché chez Wikimedia par son ISIN, une fois, puis gardé dans ta base ; jamais pour un compte ni sa banque (D-194).
- « Gérer » : dans la liste des dettes, « Supprimer » n'est plus coupé à droite.
- Calcul corrigé : sur un PEA, une assurance-vie ou un PER, saisir une ligne à sa valeur actuelle ne gonfle plus les versements ; le gain et l'impôt au retrait étaient trop bas. Sur un compte-titres ou un compte crypto, des « Titres déjà détenus » ne débitent plus le solde saisi, qui peut donc remonter (D-195).
- Import : un relevé Excel (.xlsx) se lit directement, sans passer par un CSV (D-195).
- Premiers pas : quitter un formulaire commencé demande confirmation ; des frais supérieurs à 10 % du montant aussi ; un compte vide est signalé dans Santé des données, avec le lien pour le compléter ; un graphique sans donnée le dit au lieu d'afficher une grille vide ; depuis la Démo, un bouton ramène à ton profil (D-195).
- Affichage : un nom d'actif long ne pousse plus « Modifier » et « Supprimer » hors de la carte ; les messages ne couvrent plus les Réglages et le profil ; un montant nul n'est plus rouge ni signé ; moins de barres de défilement horizontales (D-195).
- Tutoriel refait en quatre étapes, toutes facultatives : tes comptes (autant que tu veux, en partant de leur type), tes placements (importer un relevé, ou saisir ce que tu détiens aujourd'hui), protéger tes données (copie sur un autre disque, avis de nouvelle version), et ce qui te servira ensuite. Un livret seul ne réclame plus d'actif ni d'achat. Ce que tu passes se reprend depuis « Pour bien démarrer » (D-190).
- Opérations impossibles refusées, avec la raison : un ETF sur un livret, une crypto sur un PEA, un retrait supérieur au solde d'un livret, un dividende d'un titre jamais détenu, une opération avant l'ouverture du compte... Les listes ne proposent que ce que le compte peut recevoir, l'aperçu d'un import dit quelles lignes sont écartées, et Santé des données signale ce qui était déjà enregistré, sans y toucher (D-189).
- Aucune somme ne disparaît quand on réunit deux comptes ou qu'on change le type ou la devise d'un compte : les soldes et les versements s'additionnent, ou l'app dit quoi remplir. Le produit d'une vente faite sur un portefeuille crypto personnel peut en être retiré (D-191).
- Boutons : plus de contour bleu autour d'un bouton, y compris le trait bleu des boutons rouges « Supprimer » ; au clavier, le bouton atteint change de ton. Réglages, Sécurité : « Comment chiffrer le disque » n'explique que le système utilisé. Fenêtres : un clic à côté n'en ferme plus aucune, y compris celle de la clé de secours, montrée une seule fois ; le tutoriel ne se quitte que par sa croix ou son dernier bouton (D-192).
- Profil Démo : créé ou recréé environ trois fois plus vite.
- Logos : chaque actif a une image devant son nom, dans tous les tableaux : le logo de CoinGecko pour une crypto (demandé une fois, gardé dans ta base), sinon ses initiales, avec un point de sa couleur dans les graphiques ; la fiche d'un actif permet de choisir une image (PNG, JPEG, WebP, SVG) ou de revenir aux initiales (schéma v28, D-173).
- Imports : une opération Binance datée du futur est refusée, comme dans les autres imports ; le fichier CSV d'un émetteur peut avoir jusqu'à 20 000 lignes (5 000 avant), assez pour un ETF mondial (D-185).
- Sécurité : un fichier d'import, une base restaurée ou une réponse de site de cours abîmés ou faits exprès ne peuvent plus bloquer l'app ; une base restaurée est vérifiée en entier (nombres, dates, liens) avant d'être acceptée ; restaurer un export chiffré ne remet plus en service une clé de secours que cet ordinateur sait remplacée, et le message rappelle sinon quelle clé est valable ; un profil impossible à mettre à jour n'empêche plus d'ouvrir les autres ; un taux de change daté du futur est ignoré (D-184).
- Confidentialité d'un profil chiffré : les anciennes sauvegardes en clair ne sont plus recopiées sur l'autre disque, et un dossier de copie débranché est signalé dans la carte Sécurité ; les réglages de la page (Projection, Fiscalité, disposition, filtre) et les colonnes d'import retenues sont rangés dans la base du profil, donc chiffrés avec elle, au lieu du navigateur et d'un fichier commun ; le navigateur et la fenêtre ne retiennent plus les textes tapés ; sous Linux et macOS, bases et copies sont réservées à ton compte dès leur création (schéma v27, D-183).
- Fiche d'actif remplie sans clic : dès le ticker, l'ISIN ou la crypto saisis (« BTC » propose les cryptos qui correspondent), nom, devise, classe et secteur se complètent, sans jamais remplacer ce que tu as rempli ; la fiche montre des repères (rythme et dernier dividende, rendement brut, plus haut et plus bas sur un an ; capitalisation, record et nombre de jetons d'une crypto). Revenus : nouvelle carte « Dividendes des 12 prochains mois, estimés » (D-172).
- Dividendes proposés : ceux que Yahoo publie pour tes actions et ETF apparaissent dans Revenus, « Dividendes à valider », avec ta part déjà calculée (quantité détenue la veille du détachement, fractions comprises), depuis ton premier achat ; montant, date et impôt retenu se corrigent, un par un ou « Tout valider », et rien n'est enregistré sans ton accord ; ceux déjà saisis ou importés ne sont pas reproposés ; aucune requête de plus (schéma v26, D-171).
- Mac : l'app s'ouvre à l'adresse 127.0.0.1 au lieu de localhost, sans attente ; les réglages d'affichage gardés par la page (thème, ordre des cartes, Fiscalité, Projection) sont à refaire une fois, tes données ne changent pas (D-182).
- Profils : ajouter ou recréer la démo ne remplace jamais un vrai profil, même nommé « Démonstration » ; un nouveau profil ne reprend plus les sauvegardes d'un profil au nom proche ou supprimé ; le ménage de l'ancien dossier de données ne supprime que les bases prouvées identiques à celles recopiées (D-181).
- Sécurité : changer son code ou son mot de passe, refaire la clé de secours, récupérer, chiffrer ou ne plus chiffrer un profil ferme ses autres sessions ouvertes ; l'app réserve son adresse locale en IPv4 et en IPv6 (pas du côté de Windows sous WSL) et ne se fie plus au fichier de port laissé par un arrêt brutal (D-180).
- Corrections : l'alerte de variation du jour cite une seule fois un actif détenu sur plusieurs comptes ; sur mobile, le champ « Fichier CSV » ne dépasse plus de sa carte.
- Chiffrement, interface : la création d'un profil propose « Chiffrer ce profil » (coché par défaut, mot de passe de 12 caractères au moins retapé) et le tutoriel de premier lancement aussi ; une fenêtre donne la clé de secours une seule fois et ne se ferme qu'après avoir retapé l'un de ses groupes (aussi après la restauration d'une copie rechiffrée) ; « Mot de passe oublié ? » sur l'écran d'accueil et dans le menu du profil ; nouvelle carte Sécurité dans Réglages : chiffrer ou ne plus chiffrer son profil, changer le mot de passe, refaire la clé de secours, état de FileVault (Mac), guide pour chiffrer le disque (Windows, Mac, Linux), tableau triable des anciennes copies en clair à rechiffrer ou supprimer avec confirmation (D-169).
- Sécurité : seule la fenêtre (ou le navigateur) ouverte par Patrimoine peut lire ses données ; une autre session de l'ordinateur ou un autre programme reçoit un refus, même avec un profil sans code. Un ancien onglet resté ouvert après une relance affiche « Ouvre Patrimoine depuis son icône ». Le journal de l'app ne recopie plus le message des erreurs (seulement leur type) ni le dossier personnel ; la notification « forte variation » ne cite plus ni ligne ni pourcentage ; après l'import d'un fichier, un message rappelle de supprimer le relevé d'origine ; `.env` et les copies de sauvegarde sont réservés à votre compte (macOS, Linux) (D-167).
- Import : démarrer sans historique avec un relevé de positions (une ligne par titre : quantité et PRU, ou prix de revient total, ou valeur ; montant seul pour un fonds euros). Reconnu sans colonne Type, choix « Opérations / Positions à une date » et date des positions dans la fenêtre d'import ; chaque ligne devient « Titres déjà détenus » ; espèces et total écartés ; une ligne déjà détenue dans le compte n'est pas reprise ; modèle de positions à télécharger (D-165).
- Santé des données : nouvelle page (icône avec pastille à côté des Réglages) qui liste, dans un tableau triable, ce qui fausse ou fragilise un calcul : cours périmés, devise sans taux de change, retrait ou transfert sans arrivée, division d'actions probable, échéance d'achat programmé en retard, lignes sans catégorie, solde d'espèces à recaler ; chaque ligne renvoie à l'écran qui corrige ; sans réseau, rien n'est modifié (D-164).
- Divisions et regroupements d'actions : nouvelle carte dans Gérer pour les saisir ; celles publiées par Yahoo ou devinées d'après les prix saisis sont proposées, jamais appliquées seules ; les opérations restent comme sur le relevé, celles d'avant la date comptent en actions d'aujourd'hui (quantité et prix ajustés, prix de revient inchangé) ; une vente après une division n'est plus refusée (schéma v25, D-163).
- Visualisations : nouvelle carte « Exposition par secteur » (Technologie, Finance, Santé…), barres et tableau triable de la part en actions par secteur, qui suit le filtre ; « Autres » (part non classée) montré sans % ; la fiche d'actif gagne une liste « Exposition par secteur » (automatique, modèle d'indice, un seul secteur, personnalisée) ; « Remplir » donne le secteur d'une action (Yahoo), « Fichier de l'émetteur » les secteurs d'un ETF ; modèles MSCI World, ACWI, Emerging, S&P 500, Europe, Japon et Euro Stoxx 50 d'après SPDR et STOXX (schéma v24, D-159).
- Import CSV : les colonnes réglées pour un type de fichier sont retenues après l'import et reprises toutes seules la fois suivante (mêmes titres de colonnes), « Oublier » les efface (aussi depuis une liste dans Réglages), une case permet de ne pas les retenir ; elles ne sont plus perdues quand le port ou le navigateur change (D-162).
- Profils : le verrouillage après inactivité marche enfin page ouverte (les actualisations automatiques le repoussaient sans fin) : sans geste pendant le délai de Réglages (30 min par défaut), l'app revient sur « Qui consulte ? » et dit pourquoi ; bouton « Verrouiller » dans le menu du profil (D-161).
- Fiche d'actif : bouton « Fichier de l'émetteur » (ETF, fonds) qui remplit nom, ISIN, devise, puis le ticker par « Remplir », et l'exposition géographique ; modèles d'indices refaits sur les sources officielles (MSCI World, Emerging Markets et ACWI d'après les positions SPDR du 30/11/2026 et les fiches MSCI ; Stoxx Europe 600 et Euro Stoxx 50 d'après les fiches STOXX) ; texte des bandeaux du formulaire d'actif en couleur du texte, seule la barre est colorée. Il lit le fichier des positions d'un ETF (CSV, .xlsx ou « .xls » d'iShares) téléchargé sur le site de l'émetteur et reporte sa vraie répartition par pays, à vérifier puis enregistrer ; liquidités et dérivés ignorés ; ETF synthétique reconnu (Amundi, iShares Swap PEA) : son fichier ne décrit que les titres détenus, l'app prend alors le modèle de l'indice suivi ; le fichier est lu sur l'ordinateur puis oublié (D-158).
- Visualisations : nouvelle carte « Exposition géographique », carte du monde et tableau triable de la part du patrimoine investie dans chaque pays (suit le filtre de lignes). La répartition d'un actif se choisit dans sa fiche : automatique (devinée d'après l'ISIN, la place de cotation, l'indice du nom ou la devise d'un stablecoin), modèle d'indice (MSCI World, S&P 500, Emerging…), un seul pays ou personnalisée ; vue par pays ou par continent ; crypto et or comptent en « Autres », qui garde sa valeur mais ne compte pas dans les pourcentages ; « Remplir » passe en bas, à côté de « Tester le cours » ; la fiche d'actif n'a plus de champ ISIN à part (un seul champ ticker ou ISIN, sans « (facultatif) ») et finit par l'exposition ; fond de carte intégré, aucune requête nouvelle (schéma v23, D-156).
- Profils : « Modifier » (ex-« Renommer ») dans Réglages change le nom et le code (l'ancien code est redemandé) ; le code ne se change plus depuis le menu du profil ; cadenas à côté des profils protégés ; un message vert confirme chaque action ; œil des champs de code refait (on ne pouvait plus écrire après un clic) ; espace en trop retirée dans « Code de … » (D-154).
- Gérer, nouvel actif : « Ticker Yahoo ou ISIN » passe en 2e après la classe ; le bouton « Remplir » (ex-« Chercher le ticker ») complète nom, devise, classe, ISIN (titres connus) et dit ce que Yahoo n'a pas donné (frais courants) ; catégorie et couleur en dernier (D-155).
- Retouches : au premier lancement, la démo est proposée après le tutoriel (passé ou terminé) ; « Argent net placé » en violet, distinct de la courbe rouge de l'inflation ; plus de carré de couleur au survol de Plus/moins-values ; doubles flèches plus petites ; listes, champs en ligne et sélecteurs Jour/Semaine… à la hauteur d'un champ sur tous les systèmes ; l'icône d'actualisation des cours tourne partout ; le bouton « Lignes » devient « Filtres », panneau allégé (D-153).
- Mac : une nouvelle version remplace l'ancienne sans bloquer (l'icône rebondissait dans le Dock sans fenêtre) : chaque build porte son propre numéro ; parade dans le README pour les anciennes versions (D-152).
- Messages : une seule voix (tutoiement, ce qu'il faut faire, plus de texte technique ni de « inconnu » : « introuvable ») pour les refus du serveur, profils, page de démarrage, dossier de copie, Aave, comptes, actifs, listes, import et valeurs saisies ; les bandeaux vert, rouge et bleu (consigne) prennent le style de l'alerte jaune : barre colorée à gauche (D-157).
- Retouches : messages d'erreur en français, qui disent quoi faire ; Entrée passe au champ suivant et valide le formulaire au dernier ; cadenas sur la ligne du profil protégé dans le menu du profil ; boutons de la fenêtre dans la carte Aide ; les douze couleurs dans la démo, sur ses douze plus grosses lignes (D-151) ; Mac : double flèche et croix plus grandes, sans contour bleu, listes de même hauteur que les champs (D-150).
- Graphiques : au survol, le carré de couleur de chaque valeur est plein, sans contour, sur tous les graphiques ; un clic sur le graphique Plus/moins-values l'agrandit ; le titre du total indique « (filtre actif) » au lieu de « des lignes cochées » (D-149).
- Corrections : le total au centre du camembert suit le choix Financier / Brut / Net ; les dates de Performance et de Comparaison se limitent à la période qui a des données, et une date impossible revient à la dernière valide ; un bouton bloqué ne montre plus le sablier (« Importer ») ; les champs d'un formulaire restent alignés et de même hauteur (D-148).
- Vue d'ensemble : le sélecteur Financier / Brut / Net est en haut à droite de la carte, le montant principal est centré en hauteur (D-147).
- Filtre des lignes : l'icône de la barre du haut n'a plus de pastille ; le détail reste dans son infobulle (D-146).
- Évolution : la courbe « Placé moins l'inflation » suit chaque mois l'inflation officielle sur 12 mois, et l'infobulle affiche ce taux, qui change donc d'un mois à l'autre (D-145).
- Retouches de l'interface : nouvelle phrase d'accroche et cadenas sur les profils à code, anneau de répartition avec le total au centre, raccourcis de période en noir et blanc (6 mois ajouté), légendes gains/pertes, boutons d'action en bleu plein, type d'une liste de suivi choisi à sa création, « Ajouter des opérations » en deux parties comme Comptes, actions de la fenêtre déplacées dans Réglages > Général, douze couleurs au choix pour un actif (schéma v22).
- Vue d'ensemble : le chiffre principal s'appelle « Patrimoine financier » et passe d'un clic à
  « Brut » (tout ce qui est détenu) ou « Net » (brut moins les dettes). Le financier laisse de
  côté l'immobilier, les SCPI, les livrets et l'argent des comptes bancaires ; les tuiles et la
  répartition suivent le choix, gardé d'une visite à l'autre (D-143).
- Fiscalité, carte Assurance-vie plus complète : gains de chaque contrat, abattement restant de
  l'année (4 600 € ou 9 200 € en couple), plus grand rachat sans impôt sur le revenu, impôt si
  tout était racheté (versements d'avant ou d'après le 27/09/2017, seuil de 150 000 €), rachats
  de l'année avec leur part de gains, repère de transmission (D-144).
- Profil Démo complet : sept ans d'opérations fictives sur toutes les enveloppes (PEA, compte-titres
  en dollars, assurance-vie, PER, livrets, immobilier, or, prêts), achats programmés à valider,
  dividendes, ventes, cibles, listes de suivi, cryptos sur une plateforme et un portefeuille,
  récompenses, dépôts et emprunt Aave. « Recréer » dans Réglages, carte Profils, pour
  l'obtenir. Les lignes de la démo ne sont plus demandées en ligne (D-140).
- Windows : « Recréer » le profil Démo, ou supprimer un profil juste après l'avoir utilisé,
  pouvait échouer (« accès refusé ») ; corrigé.
- Patrimoine s'ouvre dans sa propre fenêtre sous Windows et macOS, et non plus dans un onglet du
  navigateur ; fermer la fenêtre arrête l'app. Un second lancement ramène la fenêtre devant.
  Taille, préférences de la page et profil ouvert sont gardés d'un lancement à l'autre. Bouton
  « Fenêtre » (⋯) de la barre du haut, sans barre de menu : recharger la page, l'ouvrir dans le
  navigateur, zoom à 100 %, montrer le dossier des données ; sous Windows, le zoom s'affiche dans
  le titre de la fenêtre (D-125, D-127).
- `--navigateur` pour garder l'ancien fonctionnement ; sous Linux, WSL ou sans moteur web
  (WebView2), le navigateur s'ouvre comme avant.
- `Patrimoine.exe` pour Windows : un dossier zippé à dézipper puis lancer par double-clic, sans
  installer Python ni ouvrir de console. Les données restent dans leur dossier, d'une version à
  l'autre ; messages dans un journal, erreur de démarrage montrée à l'écran (D-126).
- `Patrimoine.app` pour Mac à puce Apple : une image disque `.dmg`, glisser l'app dans
  Applications. Pas encore notarisée par Apple : au premier lancement, « Ouvrir quand même » dans
  Réglages Système > Confidentialité et sécurité (README). Menus de macOS en français ; quitter
  par Cmd+Q arrête proprement le serveur et la sauvegarde en cours (D-137).

- Avis de mise à jour : au premier lancement, Patrimoine demande s'il doit prévenir quand une
  nouvelle version sort. Si oui, il demande à GitHub le numéro de la dernière version une fois par
  jour, sans rien envoyer d'autre, et affiche un bandeau avec le lien vers la page de
  téléchargement. Rien n'est installé tout seul. Carte « Mises à jour » dans Gérer : changer
  d'avis, vérifier maintenant (D-129).
- Carte « Réglages » dans Gérer : cache des prix, sauvegardes gardées, verrouillage des profils,
  dossier où recopier les sauvegardes (autre disque ou clé USB, jamais un dossier réseau ni
  synchronisé) et clé CoinGecko, sans fichier `.env` ; un réglage écrit dans `.env` passe avant
  (D-130).
- « Comment ça marche » : quatre repères (où sont les données, sauvegardes, mises à jour, ce que
  l'on peut changer), lus sur l'ordinateur, dans le tutoriel (nouvelle étape 2) et dans une carte
  de Gérer. Fenêtre « Ce qui sort de cet ordinateur » : chaque service joint par l'app, ce qui lui
  est envoyé, quand, comment s'en passer, et le nombre de requêtes depuis le lancement (D-131).
- « Signaler un problème » (Gérer, et l'écran de choix du profil) : « Copier le diagnostic » montre
  puis copie un texte à coller dans le signalement (version, système, état des bases, sauvegardes,
  réglages, services joints, dernières erreurs), sans montant, nom, ticker ni chemin. Une erreur
  inattendue du serveur l'indique dans son message. `uv run python -m app.diagnostic` donne la
  même chose quand l'app ne démarre pas (D-132).
- Nouvelle interface (D-133) : cartes blanches sur fond gris, barre du haut en une ligne (logo,
  onglets au milieu, filtre, actualiser, réglages et profil à droite), icônes, boutons bleus,
  page plus large (jusqu'à 1 840 px), page de démarrage avec un mot d'accueil. Thème au choix : automatique, clair ou sombre. En thème sombre, le halo
  blanc autour des infobulles et des panneaux a disparu.
- Neuf onglets : « Comparaison » rejoint Performance ; dans une fenêtre étroite, quatre noms
  d'onglets se raccourcissent pour rester sur une ligne. Nouvelle page Réglages (roue
  dentée) : Profils, Apparence, Général, Alertes et mises à jour, Aide ; les cartes citées plus
  haut (Réglages, Mises à jour, Comment ça marche, Signaler un problème) s'y trouvent. « Gérer »
  ne garde que ce qui se saisit : opérations, import, achats programmés, comptes, actifs, dettes.
- Page de démarrage réglable (Réglages, carte Apparence, D-134) : fond au choix parmi sept, ou
  une image à toi, réduite et gardée dans le dossier des données sans ses métadonnées ; mot
  d'accueil modifiable. Commun à tous les profils de l'ordinateur.
- Gérer en quatre cartes (D-135) : « Ajouter des opérations » réunit la saisie une par une et
  l'import d'un relevé, au choix par un sélecteur ; les dettes se rangent dans la carte Comptes.
- Textes des onglets allégés (D-136) : une ligne visible au plus sous un graphique ou un tableau,
  le détail dans l'infobulle « ? » ; les mentions de prudence (pas un conseil fiscal, simulation
  et non prévision, aucun ordre passé) restent visibles.
- Comparaison à l'Euro Stoxx 50 réparée : Yahoo ne donne plus la devise de cet indice, l'app la
  connaît désormais (euro). Un autre indice sans devise affiche une erreur claire.
- Audit avant publication (D-138). Chiffres corrigés : un titre coté à Londres en pence valait
  cent fois trop ; une crypto connue de Yahoo a maintenant un cours par jour (Évolution et
  Performance ne mettent plus tout son gain sur le dernier jour, et l'aide au formulaire 2086
  estime la valeur du portefeuille au cours du jour de la cession) ; dividendes et frais en
  devise convertis au taux du jour de l'opération, comme dans Fiscalité ; plus-values d'un PEA
  reçu d'un autre compte ; plus-value latente de titres transférés entre deux comptes-titres
  (leur prix de revient était compté pour zéro) ; dette dont le capital restant dû est saisi
  après la fin prévue.
- Bugs corrigés : très petites quantités de crypto affichées « 1.2E-7 » ; un nombre démesuré ou
  une date de l'an 202 saisis par erreur bloquaient toutes les pages (refusés désormais, à la
  saisie comme à l'import) ; la base grossissait d'un cours par actif toutes les 5 minutes ; la
  comparaison au relevé oubliait les titres reçus par transfert ; quand Yahoo ne répond pas, la
  page n'attend plus dix secondes par titre.

### Publication

- Une version se publie depuis un bouton de GitHub, sans terminal (D-187).
- Publication d'une version : plus aucun paquet installé dans l'étape qui peut écrire dans le dépôt ; `uv` et `setuptools` figés pour construire l'app (D-185).
- Code ouvert sous licence GNU GPL v3 ou ultérieure ; `Patrimoine.exe` livré avec sa licence et
  celles des composants qu'il embarque (`LICENCES-TIERCES.txt`). README pour un nouvel
  utilisateur (avertissement, installation, données, ce qui sort de la machine) et `SECURITY.md`
  pour signaler une faille en privé. Un « ? » à côté de la version rappelle la licence et que les
  chiffres sont des estimations, ni conseil en investissement ni conseil fiscal (D-128).
- Modèles de signalement sur GitHub : « Signaler un problème » (avec le diagnostic) et « Proposer
  une idée », qui rappellent de ne jamais joindre de vraies données ; une faille se signale en
  privé (D-132).

### Sécurité

- Socle du chiffrement des profils (SQLCipher, AES-256) : la base d'un profil peut être chiffrée,
  sa clé rangée deux fois dans la liste des profils, enveloppée par le mot de passe (12 caractères
  au moins) et par une clé de secours ; la clé n'est en mémoire que profil ouvert ; mise à jour
  d'une base chiffrée au déverrouillage ; ses sauvegardes et son export restent chiffrés. Pas
  encore d'écran : il viendra avec la carte Profils (D-166).
- Copies d'un profil chiffré : l'export (`.patrimoine`) garde la base chiffrée et ses deux
  enveloppes, et se restaure avec le mot de passe, ou la clé de secours et un nouveau mot de
  passe ; une sauvegarde chiffrée se restaure avec le mot de passe ; le changement de dossier des
  données recopie un profil chiffré tel quel ; le diagnostic compte les profils chiffrés sans les
  ouvrir. Ménage proposé, jamais fait seul : copies en clair d'un profil chiffré (à rechiffrer
  ou supprimer), copies d'une ancienne clé, profils supprimés en clair dans la corbeille,
  versions mises de côté, ancien dossier `data/` ; rappel Time Machine sur Mac. Écran du ménage
  avec la carte Sécurité (D-168).
- L'app refuse toute requête vers une adresse qui n'est pas déclarée dans la liste « Ce qui sort
  de cet ordinateur », ou qui n'est pas en https (D-131).
- Code d'un profil : cinq essais ratés ferment le profil une minute, aussi pour le supprimer ou
  changer son code (avant, seulement pour l'ouvrir) ; fichier des réglages lisible par son seul
  propriétaire (D-138).
- `opentelemetry-api` 1.45.2 (alerte Dependabot) ; télémétrie native de FastAPI coupée d'office
  (D-122).
- Dépendances à jour (FastAPI 0.162, Starlette 1.10, httpx2 2.16...) et revues chaque semaine
  par Dependabot, avec 7 jours de recul sauf alerte de sécurité (D-123).

## 0.2.0-rc.3 - 2026-12-26

Troisième préversion d'essai de la 0.2.0 : les cinq lots de l'audit de l'interface. Le détail est
sous « Non publié » dans `CHANGELOG.md`.

- **Ajouter un placement en une seule fenêtre** : tape un nom, un ticker ou un ISIN, choisis dans la
  liste, donne la quantité. Le texte tapé part chez Yahoo et CoinGecko, jamais un montant (D-196).
- **Financier, Brut ou Net** : ton choix vaut maintenant pour la courbe, Performance et Projection.
  En Financier, choix de départ, l'immobilier, les SCPI et les livrets n'y comptent plus : « Brut »
  les remet (D-197).
- **Calcul corrigé** : sur un PEA, une assurance-vie ou un PER, l'impôt estimé pouvait être trop bas ;
  sur un compte-titres ou un compte crypto, les espèces aussi. Ces chiffres peuvent donc monter
  (D-195).
- **App allégée** : les cartes sans objet sont cachées, Gérer se lit en deux vues, l'alerte du jour a
  un seuil à part pour les cryptos (D-198).
- **Finitions** : textes et boutons plus lisibles, saisies Aave en fenêtre, blocs gris pendant le
  chargement, bouton « Choisir un dossier » pour la copie sur un autre disque (D-199).

Avant d'essayer :

- Depuis la 0.2.0-rc.1 ou la rc.2, la base ne change pas de format. Depuis une version plus ancienne,
  chaque base est copiée dans `sauvegardes/` puis mise à jour, et l'ancienne version ne pourra plus
  l'ouvrir.
- **Windows** : `Patrimoine-0.2.0-rc.3-windows.zip`, à extraire, puis lancer `Patrimoine.exe`.
  « Windows a protégé votre ordinateur » : Informations complémentaires, puis Exécuter quand même.
- **Mac à puce Apple** : `Patrimoine-0.2.0-rc.3-macos.dmg`, glisser l'app dans Applications en
  remplaçant l'ancienne, puis « Ouvrir quand même » dans Réglages Système > Confidentialité et
  sécurité.
- Ni l'un ni l'autre n'est encore signé : comparer l'empreinte du fichier à `SHA256SUMS.txt`.
- L'avis de mise à jour n'annonce pas les préversions, ni la 0.2.0 à qui a une préversion : les
  télécharger à la main.

## 0.2.0-rc.2 - 2026-12-24

Deuxième préversion d'essai de la 0.2.0, avec les retours du premier essai sur Mac. Le détail est
sous « Non publié » dans `CHANGELOG.md`.

- **Total du patrimoine** : réunir deux comptes, ou changer le type ou la devise d'un compte, ne
  fait plus disparaître d'argent. L'app additionne, ou refuse et dit quoi remplir (D-191).
- **Opérations impossibles refusées**, avec la raison : un ETF sur un livret, une crypto sur un PEA,
  un retrait supérieur au solde d'un livret... Celles déjà enregistrées ne sont pas modifiées :
  « Santé des données » les signale (D-189).
- **Tutoriel refait** : après le profil, quatre étapes que l'on peut toutes passer (D-190).
- **Logos** des grandes actions, des émetteurs d'ETF et des banques, fournis avec l'app. Ceux qui
  manquent peuvent être cherchés en ligne, chez Wikimedia : c'est coupé au départ, à activer dans
  Réglages, Logos. Wikimedia reçoit alors l'ISIN des actions concernées, jamais un montant
  (D-193, D-194).
- **Boutons et fenêtres** : plus de contour bleu autour des boutons, un clic à côté ne ferme plus
  une fenêtre, et l'aide pour chiffrer le disque n'explique que ton système (D-192).

Avant d'essayer :

- Depuis la 0.2.0-rc.1, la base ne change pas de format. Depuis une version plus ancienne, chaque
  base est copiée dans `sauvegardes/` puis mise à jour, et l'ancienne version ne pourra plus
  l'ouvrir.
- **Windows** : `Patrimoine-0.2.0-rc.2-windows.zip`, à extraire, puis lancer `Patrimoine.exe`.
  « Windows a protégé votre ordinateur » : Informations complémentaires, puis Exécuter quand même.
- **Mac à puce Apple** : `Patrimoine-0.2.0-rc.2-macos.dmg`, glisser l'app dans Applications en
  remplaçant l'ancienne, puis « Ouvrir quand même » dans Réglages Système > Confidentialité et
  sécurité.
- Ni l'un ni l'autre n'est encore signé : comparer l'empreinte du fichier à `SHA256SUMS.txt`.
- L'avis de mise à jour n'annonce pas les préversions, ni la 0.2.0 à qui a une préversion : les
  télécharger à la main.

## 0.2.0-rc.1 - 2026-12-24

Préversion d'essai de la 0.2.0, à réserver aux tests : fenêtre d'application sous Windows et Mac,
profils chiffrés, dividendes proposés, logos des actifs, expositions par pays et par secteur, santé
des données, et les corrections d'un audit de sécurité. Le détail est sous « Non publié » dans
`CHANGELOG.md`, et deviendra les notes de la 0.2.0.

- **Avant d'essayer** : au premier lancement, chaque base est copiée puis mise à jour. Une version
  plus ancienne de Patrimoine ne pourra plus l'ouvrir ; la copie d'avant est dans `sauvegardes/`.
- **Windows** : `Patrimoine-0.2.0-rc.1-windows.zip`, à extraire, puis lancer `Patrimoine.exe`.
  « Windows a protégé votre ordinateur » : Informations complémentaires, puis Exécuter quand même.
- **Mac à puce Apple** : `Patrimoine-0.2.0-rc.1-macos.dmg`, glisser l'app dans Applications, puis
  « Ouvrir quand même » dans Réglages Système > Confidentialité et sécurité.
- Ni l'un ni l'autre n'est encore signé : comparer l'empreinte du fichier à `SHA256SUMS.txt`.
- L'avis de mise à jour n'annoncera pas la 0.2.0 à cette préversion : la télécharger à la main.

## 0.1.0

Première version numérotée : tout ce qui a été construit jusqu'ici.

### Suivi

- Comptes (PEA, CTO, assurance-vie, PER, livrets, crypto, autres), actifs cotés, valeurs saisies
  à la main (fonds euros, immobilier) et dettes ; positions et prix de revient calculés à partir
  des opérations.
- Cours publics actualisés (Yahoo, CoinGecko, taux de change BCE), avec cache et repli en cas de
  panne ; aucun montant ne quitte la machine.
- Vue d'ensemble, positions, opérations, performance par période, calendrier, comparaison à un
  indice, projection et allocation cible, revenus et frais, repères fiscaux, listes de suivi,
  rendements crypto et dépôts ou emprunts Aave.
- Import CSV générique et profils Trade Republic et Binance ; achats programmés.

### Application

- Profils séparés, avec code facultatif ; tutoriel de premier lancement.
- Lancement sous Windows, macOS ou Linux, avec ou sans WSL ; port libre, une seule instance.
- Données dans un dossier hors du code ; sauvegardes automatiques relues et vérifiables.
- Mise à jour du schéma de chaque base au lancement, après une copie vérifiée.
- Numéro de version affiché dans la barre du haut et renvoyé par `/api/health`.
