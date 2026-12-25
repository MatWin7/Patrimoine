// --- Montrer ce qui te concerne (D-198) ------------------------------------------------------
// Une carte, une partie de carte ou l'onglet des cryptos ne s'affiche que si les données du profil
// s'en servent. Ce qui est caché reste nommé quelque part : un lien « Ajouter… » dans Gérer, une
// ligne en bas de Fiscalité. Recalculé à chaque chargement des comptes et actifs.

// Carte de Fiscalité -> type de compte qu'elle explique.
const TAX_CARDS = { pea: "pea", "assurance-vie": "assurance_vie", per: "per", "comptes-titres": "cto", crypto: "crypto" };
const TAX_NAMES = { pea: "PEA", assurance_vie: "assurance-vie", per: "PER", cto: "compte-titres", crypto: "compte crypto" };

const holdsCrypto = () => lists.accounts.some((a) => a.kind === "crypto") || lists.assets.some((a) => a.asset_class === "crypto");

function showRelevant() {
  const kinds = new Set(lists.accounts.map((a) => a.kind));
  const page = document.querySelector('[data-page="fiscalite"]');
  for (const [card, kind] of Object.entries(TAX_CARDS)) page.querySelector(`[data-card="${card}"]`).hidden = !kinds.has(kind);
  const missing = Object.values(TAX_CARDS).filter((kind) => !kinds.has(kind));
  const none = missing.length === Object.keys(TAX_CARDS).length;
  $("form-tax").hidden = none;
  $("tax-others").hidden = !missing.length;
  $("tax-others").textContent = none
    ? "Rien à calculer pour l'instant. Tes repères fiscaux s'affichent ici dès que tu as un PEA, une assurance-vie, un PER, un compte-titres ou un compte crypto."
    : `S'affichent ici dès que tu en as : ${missing.map((kind) => TAX_NAMES[kind]).join(", ")}.`;

  // Seulement si elle change : replacer les onglets ferait perdre le curseur du clavier.
  if (cryptoTabUseful !== holdsCrypto()) {
    cryptoTabUseful = !cryptoTabUseful;
    applyTabsOrder();
  }

  const debts = debtList.length + aaveDebts.length > 0;
  $("debts-part").hidden = !debts;
  $("debts-first").hidden = debts;

  const splits = splitsData.splits.length + splitsData.proposed.length + splitsData.probable.length > 0;
  $("card-splits").hidden = !splits;
  $("splits-first").hidden = splits || !lists.assets.some((a) => !isManual(a));
}
document.addEventListener("patrimoine:data", showRelevant);
