// --- Formulaire d'opération (ajout dans « Gérer », correction dans une fenêtre) -----------

// Une ligne visible sous le formulaire, puis le détail en infobulle (D-091) : [ligne, détail].
const OP_HINTS = {
  achat: ["Débite les espèces du compte : quantité × prix + frais."],
  vente: ["Crédite les espèces du compte : quantité × prix − frais."],
  versement: ["Argent déposé sur le compte : ajouté à ses espèces."],
  retrait: ["Argent retiré du compte : déduit de ses espèces.", "Vers un autre de tes comptes de l'app : il y arrive en versement."],
  dividende: ["Montant net crédité, ajouté aux espèces du compte.", "Dividende ou coupon reçu. Visible dans l'onglet Revenus et frais."],
  frais: ["Débités des espèces du compte.", "Droits de garde, frais de gestion... Comptés dans l'onglet Revenus et frais."],
  transfert_sortant: [
    "Titres ou crypto envoyés hors de ce compte : ni vente, ni espèces.",
    "Vers un autre de tes comptes de l'app : ils y arrivent au même prix de revient (ni gain ni perte). Prix = valeur unitaire ce jour-là, pour la performance. Vendus ailleurs ? Saisis plutôt une vente.",
  ],
  solde_initial: [
    "Titres détenus avant le suivi : ton prix de revient, sinon leur montant actuel.",
    "PRU : prix de revient unitaire, sur ton relevé. Avec le montant actuel, il devient montant ÷ quantité et la plus-value part de zéro à cette date.",
  ],
};
// Titres déjà détenus : payés par les versements du compte, ou avant le solde saisi (D-195).
const heldHint = (account) => account?.kind in DEPOSITS_WHY
  ? " Ils comptent comme payés par le champ « Versements » du compte, qui ne change pas s'il est rempli."
  : " Les espèces du compte ne changent pas.";
// Actif à valeur saisie (fonds euros, bien immobilier...) : un montant, pas de quantité (D-056).
const VALUED_HINTS = {
  achat: ["Montant investi, débité des espèces du compte.", "Mets ensuite à jour la valeur de la ligne (Gérer, « Comptes et actifs », Valeur)."],
  vente: ["Montant retiré de la ligne (rachat, vente), crédité aux espèces du compte."],
  solde_initial: ["Ce que tu y as investi avant le suivi (prix d'achat du bien, versements...).", "Saisis ensuite sa valeur actuelle avec le bouton « Valeur »."],
};

function setHint(el, line, detail = "") {
  el.replaceChildren(line, ...(detail ? [" ", makeTip(detail)] : []));
}

function fillOperationSelects(form) {
  fillSelect(form.account_id, lists.accounts, (a) => a.name);
  fillAssetSelect(form.asset_id);
  delete form.dataset.assetsFor; // liste d'actifs refaite : le filtre du compte se réapplique
  syncOperationForm(form); // devise de l'actif choisi
}

// Ce que le compte peut recevoir (D-189) : `accepts`, donné par le serveur (app/coherence.py), qui
// refuse de toute façon le reste. Le formulaire ne propose que le possible.
const acceptsAsset = (account, asset) => account.accepts.includes(asset.asset_class);
const isWallet = (account) => account.custody === "wallet"; // pas d'argent en banque (D-104)

// Comptes où peuvent arriver des titres (`asset`) ou de l'argent (sans `asset`) partis de `from`.
function destinations(from, asset = null, currency = from?.currency) {
  return lists.accounts.filter((a) => {
    if (a.id === from?.id) return false;
    if (!asset) return !isWallet(a) && (a.kind === "crypto" || !currency || a.currency === currency);
    return acceptsAsset(a, asset) && (a.kind !== "pea" || !from || ["pea", "autre"].includes(from.kind));
  });
}

// Actifs entrés un jour sur ce compte : les seuls à pouvoir en sortir ou y verser un dividende.
function enteredAssets(account) {
  const entered = (op) => (op.account_id === account?.id && ["achat", "solde_initial"].includes(op.op_type)) || op.to_account_id === account?.id;
  return new Set(lists.operations.filter((op) => op.asset_id && entered(op)).map((op) => op.asset_id));
}

const TYPES_BY_KIND = {
  livret: ["versement", "retrait", "frais"],
  crypto: ["achat", "vente", "versement", "retrait", "solde_initial", "transfert_sortant", "frais"],
};
const LEAVING = ["vente", "transfert_sortant"];

// Types proposés selon le compte (choisi en premier). En modification, celui de l'opération reste.
// Les autres sont retirés de la liste : Safari et la fenêtre Mac montrent une option masquée.
function restrictTypes(form) {
  const account = lists.accounts.find((a) => String(a.id) === form.account_id.value);
  let allowed = TYPES_BY_KIND[account?.kind] ?? form.typeOptions.map((o) => o.value);
  // Portefeuille personnel : pas d'argent en banque, sauf le produit d'une vente, à retirer (D-191).
  if (account && isWallet(account)) {
    allowed = allowed.filter((t) => !CASH_TYPES.includes(t) || (t === "retrait" && Number(account.cash) >= 0.01));
  }
  // Titres enregistrés à tort sur un livret, avant ce contrôle : ils peuvent en sortir.
  if (account?.kind === "livret" && enteredAssets(account).size) allowed = [...allowed, ...LEAVING];
  const current = form.op_type.value;
  const kept = form.typeOptions.filter((o) => allowed.includes(o.value) || (form.dataset.id && o.value === current));
  form.op_type.replaceChildren(...kept);
  form.op_type.value = kept.some((o) => o.value === current) ? current : allowed[0];
}

// Actifs proposés selon le compte et le type. En modification, celui de l'opération reste.
function restrictAssets(form) {
  const account = lists.accounts.find((a) => String(a.id) === form.account_id.value);
  const type = form.op_type.value;
  const entering = !LEAVING.includes(type) && type !== "dividende";
  const key = `${account?.id ?? ""} ${entering ? "entre" : type}`;
  if (form.dataset.assetsFor === key) return;
  form.dataset.assetsFor = key;
  const entered = enteredAssets(account);
  const current = form.asset_id.value;
  const possible = (a) => !account || (entering ? acceptsAsset(account, a) : entered.has(a.id) && !(type === "dividende" && a.asset_class === "crypto"));
  const shown = lists.assets.filter((a) => possible(a) || (form.dataset.id && String(a.id) === current));
  const sold = shown.filter((a) => a.sold_out);
  const group = document.createElement("optgroup");
  group.label = "Soldés";
  group.append(...sold.map((a) => new Option(assetLabel(a), a.id)));
  form.asset_id.replaceChildren(...shown.filter((a) => !a.sold_out).map((a) => new Option(assetLabel(a), a.id)), ...(sold.length ? [group] : []));
  if (shown.some((a) => String(a.id) === current)) form.asset_id.value = current;
}

// Listes entières, le temps de remplir le formulaire d'office ; `syncOperationForm` les réduit.
function offerAll(form) {
  form.op_type.replaceChildren(...form.typeOptions);
  fillAssetSelect(form.asset_id);
  delete form.dataset.assetsFor;
}

// Rien à choisir : dire pourquoi plutôt que laisser enregistrer.
function nothingToPick(form, type) {
  if (form.asset_id.options.length || CASH_TYPES.includes(type) || type === "frais") return "";
  if (LEAVING.includes(type) || type === "dividende") return "Aucun titre n'est encore entré sur ce compte : saisis d'abord un achat, ou des titres déjà détenus.";
  return lists.assets.length ? "Aucun de tes actifs ne peut aller sur ce compte : ajoutes-en un dans « Actifs », ou change de compte." : "Ajoute d'abord un actif.";
}

// Champs affichés selon le type : titres (actif, quantité, prix, frais), titres déjà détenus
// (quantité, puis PRU ou montant actuel) ou montant seul.
const OPTIONAL_FIELDS = { initial: ["unit_price", "line_value"] }; // l'un ou l'autre, vérifié par le serveur

function syncOperationForm(form) {
  restrictTypes(form);
  restrictAssets(form);
  const type = form.op_type.value;
  const asset = lists.assets.find((a) => String(a.id) === form.asset_id.value);
  const amountOnly = CASH_TYPES.includes(type) || type === "frais";
  const valued = !amountOnly && type !== "dividende" && isManual(asset);
  const want = amountOnly ? "cash" : type === "dividende" ? "income" : valued ? "valued" : type === "solde_initial" ? "initial" : "trade";
  const optional = ["fees", "offered", "tax_withheld", ...(OPTIONAL_FIELDS[want] ?? [])];
  for (const label of form.querySelectorAll("[data-for]")) {
    const on = label.dataset.for.split(" ").includes(want) && (!label.hasAttribute("data-buy-only") || type === "achat");
    label.hidden = !on;
    for (const input of label.querySelectorAll("input, select")) {
      input.disabled = !on; // un champ désactivé n'est pas envoyé
      input.required = on && !optional.includes(input.name);
    }
  }
  form.querySelector("[data-price-label]").textContent = want === "initial" ? `Prix de revient${asset ? ` (${asset.currency})` : ""}` : "Prix unitaire";
  // Montant et PRU dans la devise de cotation de l'actif (ex. USD pour une crypto cotée en dollars).
  form.querySelector("[data-asset-cur]").textContent = asset ? ` (${asset.currency})` : "";
  form.querySelector("[data-amount-label]").textContent = valued || want === "income"
    ? `${type === "solde_initial" ? "Montant investi" : "Montant"}${asset ? ` (${asset.currency})` : ""}`
    : "Montant";
  const account = lists.accounts.find((a) => String(a.id) === form.account_id.value);
  const nothing = nothingToPick(form, type);
  const [line, detail = ""] = (valued ? VALUED_HINTS : OP_HINTS)[type] ?? [""];
  if (nothing) setHint(form.querySelector("[data-hint]"), nothing);
  else setHint(form.querySelector("[data-hint]"), line, detail + (type === "solde_initial" ? heldHint(account) : ""));
  form.querySelector("button[type=submit]").disabled = Boolean(nothing);
  // Vente d'un compte crypto (D-066) : échange non imposable, valeur globale du portefeuille.
  const cryptoSale = type === "vente" && account?.kind === "crypto" && !valued;
  for (const label of form.querySelectorAll("[data-crypto-sale]")) {
    const on = cryptoSale && !(label.hasAttribute("data-crypto-value") && form.crypto_swap.checked);
    label.hidden = !on;
    for (const input of label.querySelectorAll("input")) input.disabled = !on;
  }
  // Achat de crypto (D-092) : type de récompense, si une part est offerte (onglet Rendements crypto).
  const cryptoBuy = type === "achat" && !valued && (account?.kind === "crypto" || asset?.asset_class === "crypto");
  for (const label of form.querySelectorAll("[data-crypto-reward]")) {
    label.hidden = !cryptoBuy;
    for (const input of label.querySelectorAll("select")) input.disabled = !cryptoBuy;
  }
  // Transfert sortant ou retrait (D-085) : vers un autre compte de l'app, ou hors de l'app.
  const transfer = type === "transfert_sortant" || type === "retrait";
  // En modification, l'arrivée enregistrée reste proposée : la retirer l'effacerait en silence.
  const possible = destinations(account, type === "retrait" ? null : asset);
  const kept = form.dataset.id && form.dataset.to !== form.account_id.value ? form.dataset.to : "";
  const to = form.to_account_id;
  const chosen = to.value;
  to.replaceChildren(new Option("Hors de l'app", ""),
    ...lists.accounts.filter((a) => possible.includes(a) || (kept && String(a.id) === kept)).map((a) => new Option(a.name, a.id)));
  to.value = [...to.options].some((o) => o.value === chosen) ? chosen : "";
  for (const label of form.querySelectorAll("[data-transfer]")) {
    const on = transfer && !(label.hasAttribute("data-transfer-text") && to.value);
    label.hidden = !on;
    for (const input of label.querySelectorAll("input, select")) input.disabled = !on;
  }
}

// Destination d'un transfert sortant ou d'un retrait (D-085), absente ailleurs.
function transferBody(f) {
  return { to_account_id: f.to_account_id ? Number(f.to_account_id) : null, destination: orNull(f.destination ?? "") };
}

function operationBody(form) {
  const f = Object.fromEntries(new FormData(form));
  const body = { account_id: Number(f.account_id), op_type: f.op_type, op_date: f.op_date, note: orNull(f.note) };
  if (CASH_TYPES.includes(f.op_type) || f.op_type === "frais") return { ...body, amount: cleanDecimal(f.amount), ...transferBody(f) };
  if (f.op_type === "dividende") return { ...body, asset_id: Number(f.asset_id), amount: cleanDecimal(f.amount), tax_withheld: cleanDecimal(f.tax_withheld ?? "") };
  if (isManual(lists.assets.find((a) => String(a.id) === f.asset_id))) {
    // Valeur saisie : le serveur convertit le montant en parts au dernier prix connu.
    return { ...body, asset_id: Number(f.asset_id), amount: cleanDecimal(f.amount), fees: cleanDecimal(f.fees ?? "") ?? "0" };
  }
  if (f.op_type === "solde_initial") {
    // PRU ou montant actuel : le serveur calcule le PRU en Decimal (montant ÷ quantité).
    if (!cleanDecimal(f.unit_price ?? "") && !cleanDecimal(f.line_value ?? "")) {
      throw new Error("Indique ton prix de revient, ou le montant actuel de la ligne.");
    }
    return {
      ...body,
      asset_id: Number(f.asset_id),
      quantity: cleanDecimal(f.quantity),
      unit_price: cleanDecimal(f.unit_price ?? ""),
      amount: cleanDecimal(f.line_value ?? ""),
    };
  }
  return {
    ...body,
    asset_id: Number(f.asset_id),
    quantity: cleanDecimal(f.quantity),
    unit_price: cleanDecimal(f.unit_price),
    fees: cleanDecimal(f.fees ?? "") ?? "0",
    offered: cleanDecimal(f.offered ?? ""), // part payée par la plateforme (D-076), achat seulement
    reward_kind: f.reward_kind || null, // achat de crypto offert (D-092)
    crypto_swap: f.crypto_swap === "on", // champs désactivés hors vente crypto : absents
    portfolio_value: cleanDecimal(f.portfolio_value ?? ""),
    ...transferBody(f),
  };
}

// `onCancel` : « Annuler » d'une correction ; absent dans « Gérer », où le formulaire reste ouvert.
// Crée une copie du formulaire dans `container` ; `onSaved` reçoit l'opération enregistrée.
function operationForm(container, onSaved, onCancel = null) {
  const form = $("tpl-operation").content.firstElementChild.cloneNode(true);
  container.replaceChildren(form);
  const cancel = form.querySelector("[data-cancel]");
  cancel.hidden = !onCancel;
  if (onCancel) cancel.addEventListener("click", onCancel);
  form.typeOptions = [...form.op_type.options];
  fillOperationSelects(form);
  form.op_date.value = isoDate(new Date());
  form.op_type.addEventListener("change", () => syncOperationForm(form));
  form.asset_id.addEventListener("change", () => syncOperationForm(form));
  form.account_id.addEventListener("change", () => syncOperationForm(form));
  form.crypto_swap.addEventListener("change", () => syncOperationForm(form));
  form.to_account_id.addEventListener("change", () => syncOperationForm(form));
  syncOperationForm(form);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const id = form.dataset.id;
    try {
      const body = operationBody(form);
      const asset = lists.assets.find((a) => a.id === body.asset_id);
      const gross = body.amount ?? Number(body.quantity) * Number(body.unit_price);
      if (body.fees && !await confirmFees(body.fees, gross, asset?.currency ?? "EUR")) return;
      const op = await api(id ? `/api/operations/${id}` : "/api/operations", {
        method: id ? "PATCH" : "POST",
        body: JSON.stringify(body),
      });
      await onSaved(op, form);
    } catch (err) {
      showMessage(err.message, true);
    }
  });
  return form;
}

// Carte « Ajouter des opérations » (D-135) : deux parties séparées par un trait, comme Comptes et
// Dettes. Le tutoriel, la vérification d'un compte et le bouton « Nouvelle opération » de
// Positions amènent sur la bonne partie.
function showOperationMode(mode) {
  const target = mode === "import" ? $("card-import") : $("new-operation");
  target.scrollIntoView({ behavior: "smooth", block: "center" });
}
document.addEventListener("operationmode", (e) => showOperationMode(e.detail));
document.addEventListener("click", (e) => {
  const link = e.target.closest("[data-operation-open]");
  if (link) requestAnimationFrame(() => showOperationMode(link.dataset.operationOpen));
});

const newOperation = operationForm($("new-operation"), async (op, form) => {
  const agree = op.op_type === "vente" ? "e" : ""; // « Vente enregistrée »
  showMessage(op.op_type === "solde_initial" ? "Ligne enregistrée." : `${TYPES_FULL[op.op_type]} enregistré${agree}.`);
  // Compte, type et date restent : pratique pour saisir plusieurs opérations à la suite.
  for (const name of ["quantity", "unit_price", "line_value", "fees", "amount", "note", "portfolio_value", "offered", "tax_withheld", "destination"]) newOperation.elements[name].value = "";
  newOperation.crypto_swap.checked = false;
  newOperation.reward_kind.value = "";
  syncOperationForm(newOperation);
  await refresh();
});

const editOperation = operationForm($("edit-operation"), async () => {
  $("dlg-operation").close();
  showMessage("Opération modifiée.");
  await refresh();
}, () => $("dlg-operation").close());

function openOperationEdit(op) {
  const form = editOperation;
  form.dataset.id = op.id;
  form.dataset.to = op.to_account_id ?? "";
  fillOperationSelects(form);
  offerAll(form);
  for (const name of ["op_type", "account_id", "asset_id", "op_date", "note"]) form.elements[name].value = op[name] ?? "";
  // Nombres affichés à la française (virgule), comme on les saisit.
  for (const name of ["quantity", "unit_price", "fees", "amount", "portfolio_value", "offered", "tax_withheld"]) form.elements[name].value = op[name]?.replace(".", ",") ?? "";
  form.crypto_swap.checked = Boolean(op.crypto_swap);
  form.reward_kind.value = op.reward_kind ?? "";
  if (isManual(lists.assets.find((a) => a.id === op.asset_id)) && op.gross) form.amount.value = op.gross.replace(".", ",");
  form.line_value.value = ""; // le PRU enregistré suffit
  form.destination.value = op.destination ?? "";
  syncOperationForm(form); // comptes de destination selon le compte de départ
  form.to_account_id.value = op.to_account_id ?? "";
  syncOperationForm(form);
  openForm($("dlg-operation"));
}

// « l'achat de 2 ETF Monde », « le versement de 500 € » : ce qui va disparaître, en clair.
const OPERATION_WORDS = {
  achat: "l'achat", vente: "la vente", solde_initial: "la ligne", transfert_sortant: "le transfert",
  dividende: "le dividende", frais: "les frais", versement: "le versement", retrait: "le retrait",
};
function operationText(op) {
  const word = OPERATION_WORDS[op.op_type] ?? "l'opération";
  const manual = isManual(lists.assets.find((a) => a.id === op.asset_id));
  if (op.asset && op.quantity && !manual) return `${word} de ${quantityText(op.quantity)} ${op.asset}`;
  const amount = op.total ? ` de ${formatDecimal(op.total.replace("-", ""), op.currency)}` : "";
  return `${word}${amount}${op.asset ? ` (${op.asset})` : ""}`;
}

async function deleteOperation(op) {
  if (!await askConfirm(`Supprimer ${operationText(op)} du ${frDate(op.op_date)} ?`)) return;
  try {
    await api(`/api/operations/${op.id}`, { method: "DELETE" });
    showMessage("Opération supprimée.");
    await refresh();
  } catch (err) {
    showMessage(err.message, true);
  }
}

// --- Comptes et actifs : une fenêtre pour ajouter ou modifier ----------------------------

function fillForm(form, item, defaults) {
  for (const input of form.elements) {
    if (!input.name) continue;
    const value = item ? item[input.name] : defaults[input.name];
    if (input.type === "checkbox") { input.checked = Boolean(value); continue; }
    const text = value === null || value === undefined ? "" : String(value);
    input.value = input.inputMode === "decimal" ? text.replace(".", ",") : text;
  }
}

// Champs utiles selon la classe d'actif ou le type de compte : `data-for="etf action"`.
// Un champ rempli en base reste visible même s'il ne sert plus, pour ne rien effacer en
// silence ; un champ masqué est remis à vide (devise : EUR) avant l'envoi.
function syncFieldsFor(form, value, stored) {
  for (const el of form.querySelectorAll("[data-for]")) {
    const input = el.querySelector("input, select");
    const saved = input && stored ? stored[input.name] : null;
    const keep = saved !== null && saved !== undefined && saved !== "" && !(input.name === "currency" && saved === "EUR");
    el.hidden = !el.dataset.for.split(" ").includes(value) && !keep;
    if (el.hidden && input) input.value = input.name === "currency" ? "EUR" : "";
  }
}

// `preset` : champs pré-remplis d'un nouveau compte (partie d'un relevé importé, D-071).
function openAccount(account = null, preset = {}) {
  const form = $("form-account");
  form.dataset.id = account?.id ?? "";
  fillForm(form, account, { kind: "pea", currency: "EUR", ...preset });
  delete form.abroad.dataset.touched;
  if (!account) guessCustody(form);
  form.deposits_before.value = account && account.deposits_before !== "0" ? account.deposits_before.replace(".", ",") : "";
  syncAccountForm();
  $("dlg-account-title").textContent = account ? `Modifier « ${account.name} »` : "Ajouter un compte";
  openForm($("dlg-account"));
}

// Champ d'espèces selon le type de compte (D-075). PEA, assurance-vie, PER : « Versements »,
// indispensable à leur fiscalité, espèces déduites (D-062). Livret, CTO, crypto, Autre : les
// espèces lues chez la banque, puis les opérations suivantes. Immobilier : aucun des deux.
const CASH_ENTERED = ["livret", "cto", "crypto", "autre"];
const DEPOSITS_WHY = {
  pea: "Le total versé sur le PEA (ta banque l'affiche). Il sert au plafond de 150 000 € et à l'impôt au retrait (gain = valeur − versements).",
  assurance_vie: "Le total des primes versées. L'impôt d'un rachat porte sur la part de gains (valeur − versements).",
  per: "Le total versé sur le PER. Ceux de l'année sont déductibles ; à la sortie, versements et gains sont imposés différemment.",
};

// Noms proposés dans « Établissement » selon la garde, et devinette de la garde et de « à
// l'étranger » d'après le nom et l'établissement (D-104). Mêmes listes que app/custody.py.
const CUSTODY_NAMES = {
  exchange: ["Binance", "Kraken", "Coinbase", "Bitpanda", "Bitstamp", "Bybit", "OKX", "KuCoin", "Crypto.com", "Gemini", "Bitget", "Bitvavo", "Paymium", "Coinhouse", "Revolut", "Trade Republic"],
  wallet: ["Ledger", "Trezor", "MetaMask", "Rabby", "Phantom", "Trust Wallet", "Exodus", "Rainbow", "Coinbase Wallet", "Tangem", "Keystone", "BitBox", "Electrum", "Sparrow"],
};
const ABROAD_NAMES = ["binance", "kraken", "coinbase", "bitpanda", "bitstamp", "bybit", "okx", "kucoin", "crypto.com", "gemini", "bitget", "bitvavo", "revolut", "trade republic", "degiro", "interactive brokers", "scalable", "n26", "saxo", "freedom24"];

function guessCustody(form) {
  const text = `${form.name.value} ${form.institution.value}`.toLowerCase();
  const has = (names) => names.some((n) => text.includes(n.toLowerCase()));
  if (form.kind.value === "crypto" && !form.custody.value) {
    form.custody.value = has([...CUSTODY_NAMES.wallet, "aave"]) ? "wallet" : has(CUSTODY_NAMES.exchange) ? "exchange" : "";
  }
  if (!form.dataset.id && !form.abroad.dataset.touched) form.abroad.checked = has(ABROAD_NAMES);
}

function syncAccountForm() {
  const form = $("form-account");
  const kind = form.kind.value;
  const stored = lists.accounts.find((a) => String(a.id) === form.dataset.id);
  syncFieldsFor(form, kind, stored);
  const wallet = kind === "crypto" && form.custody.value === "wallet";
  const names = kind === "crypto" ? CUSTODY_NAMES[form.custody.value] ?? [...CUSTODY_NAMES.exchange, ...CUSTODY_NAMES.wallet] : [];
  $("account-institutions").replaceChildren(...names.map((n) => new Option(n)));
  $("account-abroad").hidden = wallet || kind === "immobilier"; // rien à déclarer
  // Un portefeuille personnel ne contient pas d'euros : pas de champ Espèces, sauf solde déjà saisi.
  const entered = CASH_ENTERED.includes(kind) && !(wallet && !(stored && Number(stored.cash)));
  const deposits = kind in DEPOSITS_WHY;
  for (const el of form.querySelectorAll("[data-kind]")) el.hidden = el.dataset.kind === "cash" ? !entered : !deposits;
  $("account-deposits-tip").dataset.tip = `${DEPOSITS_WHY[kind] ?? ""} Les opérations « Versement » saisies ensuite s'y ajoutent. Les espèces en découlent : versements + ventes + dividendes − achats − frais − retraits ; un achat plus gros que les versements suppose un versement plus tôt.`;
  $("account-cash-label").textContent = kind === "livret" ? "Solde du livret aujourd'hui" : "Espèces aujourd'hui";
  $("account-cash-tip").dataset.tip = kind === "livret"
    ? "Ce solde devient la référence ; les versements et retraits enregistrés ensuite le feront bouger."
    : "Les espèces disponibles sur le compte, comme ta banque les affiche (« solde espèces », « liquidités ») ; 0 si tout est investi, ou si la plateforme mélange espèces et compte courant (Trade Republic). Les opérations enregistrées ensuite le font bouger ; un achat sans assez d'espèces compte un versement supposé.";
  const account = lists.accounts.find((a) => String(a.id) === form.dataset.id);
  // Compte d'avant D-075 : espèces encore déduites de l'ancien champ, à confirmer une fois.
  const legacy = account && entered && kind !== "livret" && !account.cash_date;
  $("account-cash-warn").hidden = !legacy;
  if (legacy) $("account-cash-warn").textContent = "À vérifier : ces espèces sont encore calculées avec l'ancien champ « Versements ». Compare-les avec ta banque, corrige si besoin, puis enregistre : elles deviendront la référence.";
  // Anti-doublon : le total de la banque contient déjà les versements saisis en opérations.
  const entered_ops = account && deposits ? account.deposits_entered : "0";
  const warn = $("account-deposits-warn");
  warn.hidden = Number(entered_ops) === 0;
  if (!warn.hidden) {
    warn.textContent = `Attention : ${formatDecimal(entered_ops, account.currency)} d'opérations « Versement » sont déjà saisies sur ce compte et s'ajoutent à ce champ. Si tu reportes le total affiché par ta banque, retire-les de ce chiffre pour ne pas les compter deux fois.`;
  }
}
$("form-account").kind.addEventListener("change", () => { guessCustody($("form-account")); syncAccountForm(); });
$("form-account").custody.addEventListener("change", syncAccountForm);
$("form-account").abroad.addEventListener("change", (e) => { e.target.dataset.touched = "1"; });
for (const name of ["name", "institution"]) {
  $("form-account")[name].addEventListener("change", () => { guessCustody($("form-account")); syncAccountForm(); });
}
