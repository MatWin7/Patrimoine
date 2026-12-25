# Principes d'interface

Ce que l'utilisateur attend d'un écran de Patrimoine, tiré de ses retours. À lire avant de changer `web/`. Les règles techniques (jetons, tableaux, infobulles, fichiers) sont dans `CLAUDE.md`, les raisons dans `docs/decisions.md`.

En une phrase : **un tableau de bord sobre, où l'on trouve le chiffre cherché sans lire de texte.** Ordinateur d'abord, mais rien ne casse à 390 px.

## Montrer seulement ce qui sert

| Oui | Non |
| --- | --- |
| Chaque classe d'actif et chaque type de compte n'affiche que ses champs | Un champ grisé ou marqué « (facultatif) » |
| Une ligne de texte au plus sous un titre, le reste dans l'infobulle « ? » | Un paragraphe d'explication dans une carte |
| Une liste déroulante quand il y a beaucoup de comptes | Une rangée de boutons qui déborde |
| Un avis seulement quand il y a quelque chose à faire | Un bandeau permanent |
| Une carte seulement si les données s'en servent, et son nom quelque part sinon | Une carte PER sans PER |

## Placer

- **Les champs se suivent dans la grille**, alignés, sur la même hauteur. Un libellé tient sur une ligne : s'il passe à deux, il décale son champ.
- **Ce qui se déroule va en dernier** : une zone qui grandit (répartition par pays) ne pousse pas les autres champs.
- **Les actions d'un formulaire sont en bas**, côte à côte, « Annuler » à gauche de l'action. Rien à cliquer pour ce que l'app peut chercher seule : « Réessayer » seulement après un échec.
- **D'abord les champs indispensables**, le reste replié sous « Plus de détails ».
- **Les cadres restent** autour d'un groupe de chiffres ou d'un tableau. Pour alléger, adoucir le fond, pas supprimer le cadre.
- **Les onglets restent en haut, sur une ligne**, avec leur nom complet. Pas de menu à gauche.
- **La page utilise la largeur de la fenêtre.**

## Montrer l'état

- Le choix actif se voit **sans hésiter, surtout en sombre** : pastille pleine, pas un simple relief.
- Le texte et la zone de survol **remplissent** leur bouton ou leur segment : pas de petit rectangle au milieu d'un grand.
- Une action en cours se voit (l'icône « Actualiser » tourne) ; un premier chargement montre des blocs gris, jamais « – » ni une page blanche.

## Couleurs

- **Les actions sont en couleur** : bouton principal en bleu plein, liens « Vérifier », « Modifier » et « Supprimer » colorés. Le gris a été refusé deux fois.
- **Rouge = perte ou erreur**, vert = gain ou succès, jaune = alerte, bleu = consigne neutre. Une courbe sans rapport avec une perte n'est ni rouge ni orange à côté du rouge.
- **Bandeaux** : texte de la couleur normale du texte, cadre de la couleur du sens.
- Dans l'infobulle d'un graphique, les carrés de couleur ne se touchent pas, et disparaissent quand la barre dit déjà la même chose.
- **Contraste d'au moins 4,5 pour 1** pour tout texte, vérifié par `tests/test_contraste.py`.
- **Aucun contour d'une autre couleur autour d'un bouton**, même atteint au clavier : il change de ton. Demandé deux fois.

## Fenêtres

- **Un clic à côté ne ferme jamais une fenêtre** : seulement sa croix, « Annuler » ou Échap. Le tutoriel ignore aussi Échap. Les menus (Filtres, profil) se ferment, eux, en cliquant ailleurs.

## Chiffres

- Ce qui n'est pas réparti (« Autres ») garde sa valeur, mais ne compte pas dans les pourcentages.
- Une estimation se présente comme une estimation, avec sa limite principale.
- Tout tableau se trie par ses en-têtes.
- Un prix a deux décimales, davantage seulement sous l'unité ; une quantité, huit au plus ; le nombre exact est au survol. Un gain porte son signe.

## Messages

- **Tutoiement**, phrase complète, français simple. Jamais de jargon ni d'erreur technique brute.
- Une erreur dit **quoi faire** : « Ce fichier n'est pas lisible. Enregistre-le en CSV et réessaie. »

## Avant de livrer un écran

1. Une retouche s'applique à **tous les éléments semblables**, pas seulement à celui de la capture. Dire en une phrase ce qui a été aligné en plus.
2. Regarder l'écran en clair, en sombre et à 390 px, survols et états actifs compris, **après avoir navigué entre les onglets**.
3. Comparer à la demande : si le rendu n'est pas ce qui était voulu, corriger avant d'en parler.

Un nouveau retour de l'utilisateur qui vaut pour toute l'app s'ajoute ici, en une ligne.
