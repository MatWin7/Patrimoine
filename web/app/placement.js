// --- Ajouter un placement en une fenêtre (D-196) ------------------------------------------
// On tape un nom, on choisit dans la liste, on donne le compte, la quantité et le prix de revient.
// La même fenêtre modifie un actif, ou en crée un depuis un relevé : sans recherche ni quantité.
// Seul le texte cherché part (app/recherche.py), jamais un montant.

// Ajout en cours : `picked` choix fait, `asset` actif déjà suivi, `price` cours en `currency`.
// null quand la fenêtre modifie un actif ou en crée un depuis un relevé.
let placement = null;
let placementTimer;
let placementRun = 0; // une réponse arrivée après une autre frappe est ignorée

// Placements sans cours public : leur valeur se saisit. `name` : proposé, `example` : à écrire.
const UNQUOTED = {
  fonds_euros: { label: "Fonds euros", name: "Fonds euros" },
  scpi: { label: "SCPI", example: "ex. SCPI de rendement" },
  immobilier: { label: "Immobilier", example: "ex. Appartement à Lyon" },
  autre: { label: "Autre", example: "ex. Or physique, prêt à un proche" },
};
const NO_ACCOUNT = "aucun"; // suivre le cours sans rien détenir
const fieldOf = (name) => $("form-asset")[name].closest("label");
const plainText = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim();
// "231.4" -> « 231,40 USD » : deux décimales au moins, comme un prix.
function quoteText(price, currency) {
  const [int, decimals = ""] = roundDecimal(price).split(".");
  return formatDecimal(`${int}.${decimals.padEnd(2, "0")}`, currency);
}
const isUnquoted = () => {
  const form = $("form-asset");
  const ticker = form.ticker.value.trim().toUpperCase();
  return (!ticker || ISIN_RE.test(ticker)) && !form.coingecko_id.value.trim();
};

// --- Ce que la fenêtre montre ---

function openPlacementMode(adding) {
  clearTimeout(placementTimer);
  placementRun += 1;
  placement = adding ? { picked: null, asset: null, price: null, currency: null } : null;
  $("placement-find").hidden = !adding;
  $("placement-query").value = "";
  $("asset-more").open = false;
  releaseChips();
  showPlacementResults([]);
  showPlacementStatus("");
}

// Champs à leur place : à l'ajout, seuls ceux que la recherche ne remplit pas restent visibles.
function layoutAssetForm() {
  const form = $("form-asset");
  const crypto = form.asset_class.value === "crypto";
  const named = Boolean(placement?.picked?.unquoted); // sans recherche, le nom est à écrire
  const focused = document.activeElement;
  const identity = $("asset-identity");
  const home = placement ? $("asset-more-fields") : $("asset-main");
  if (identity.parentElement !== home) home.prepend(identity);
  const [coin, ticker] = [fieldOf("coingecko_id"), fieldOf("ticker")];
  const wanted = [
    ...(named ? [] : [fieldOf("name")]), $("asset-currency-hint"),
    fieldOf("asset_class"), ...(crypto ? [coin] : [ticker, coin]), fieldOf("currency"),
  ];
  if (named) { if (fieldOf("name").parentElement !== $("asset-main")) $("asset-main").prepend(fieldOf("name")); }
  if (wanted.some((el, i) => identity.children[i] !== el)) identity.prepend(...wanted);
  // Crypto : son ticker Yahoo, utile au seul historique, passe avec les détails (D-195).
  if (crypto) fieldOf("color").after(ticker);
  if (focused !== document.activeElement && form.contains(focused)) focused.focus(); // déplacé, il le perd
  $("asset-more-list").textContent = `${placement && !named ? "nom, " : ""}catégorie, frais, couleur, logo, pays, secteurs`;
  const chosen = !placement || Boolean(placement.picked);
  $("asset-more").hidden = !chosen || Boolean(placement?.asset);
  $("asset-main").hidden = !chosen;
  $("placement-holding").hidden = !placement?.picked;
  form.querySelector("button[type=submit]").disabled = !chosen;
}

// Compte, quantité et prix de revient, ou valeur et montant investi sans cours public.
function syncHolding() {
  const form = $("form-asset");
  const select = form.account_id;
  if (!placement?.picked) {
    // Champs cachés : désactivés, sinon ils bloquent l'envoi de la fiche qu'on modifie.
    for (const input of $("placement-holding").querySelectorAll("input, select")) input.disabled = true;
    return;
  }
  select.disabled = false;
  const { asset } = placement;
  // « Aucun » mis faute de compte possible ne reste pas pour un autre placement.
  const before = select.value === NO_ACCOUNT && placement.noAccount ? "" : select.value;
  const fits = lists.accounts.filter((a) => acceptsAsset(a, { asset_class: form.asset_class.value }));
  const none = asset ? [] : [new Option("Aucun pour l'instant", NO_ACCOUNT)];
  const ask = fits.length > 1 ? [Object.assign(new Option("Choisis un compte", ""), { disabled: true, hidden: true })] : [];
  select.replaceChildren(...ask, ...fits.map((a) => new Option(a.name, a.id)), ...none);
  select.value = [...select.options].some((o) => o.value === before) ? before : ask.length ? "" : select.options[0]?.value ?? "";
  select.required = true;
  placement.noAccount = !fits.length;
  const held = select.value !== NO_ACCOUNT && fits.length > 0;
  const unquoted = isUnquoted();
  for (const label of $("placement-holding").querySelectorAll("[data-holding]")) {
    const on = held && (label.dataset.holding === "manual") === unquoted;
    label.hidden = !on;
    for (const input of label.querySelectorAll("input, select")) input.disabled = !on;
  }
  form.quantity.required = held && !unquoted;
  form.value.required = held && unquoted;
  const currency = form.currency.value.trim().toUpperCase() || "EUR";
  $("placement-value-label").textContent = `Valeur aujourd'hui (${currency})`;
  $("placement-invested-label").textContent = `Montant investi (${currency})`;
  // Titre en dollars : un relevé français donne souvent le prix de revient en euros.
  const picker = form.price_currency;
  const choices = currency === "EUR" ? [] : ["EUR", currency];
  const kept = picker.value;
  picker.replaceChildren(...choices.map((c) => new Option(c, c)));
  picker.hidden = !choices.length;
  if (choices.includes(kept)) picker.value = kept;
  const known = placement.price !== null && placement.currency === currency;
  form.unit_price.required = held && !unquoted && !known;
  showWorth(fits, held, unquoted, currency, known);
}

function showWorth(fits, held, unquoted, currency, known) {
  const form = $("form-asset");
  const { asset, price, searching } = placement;
  const account = fits.find((a) => String(a.id) === form.account_id.value);
  const parts = [];
  if (!fits.length) {
    parts.push(asset ? "Aucun de tes comptes ne peut contenir ce placement : ajoute d'abord un compte."
      : "Aucun de tes comptes ne peut contenir ce placement. Enregistre-le seul, ou ajoute d'abord un compte.");
  } else if (!unquoted) {
    const quantity = Number(cleanDecimal(form.quantity.value));
    if (searching) parts.push("Recherche du cours…");
    else if (known && held && quantity > 0) {
      parts.push(`Valeur aujourd'hui : ${formatDecimal((quantity * Number(price)).toFixed(2), currency)} (${formatDecimal(cleanDecimal(form.quantity.value))} × ${quoteText(price, currency)}).`);
      if (!form.unit_price.value.trim()) parts.push("Sans prix de revient, ton gain part de zéro aujourd'hui.");
    } else if (known) parts.push(`Cours : ${quoteText(price, currency)}.`);
  }
  if (asset && account && enteredAssets(account).has(asset.id)) {
    parts.push("Tu en as déjà sur ce compte : ce que tu saisis ici s'y ajoute.");
  }
  $("placement-worth").textContent = parts.join(" ").replace(/ (€|×|[A-Z]{3}\b)/g, "\u00a0$1"); // un montant ne se coupe pas
  $("placement-worth").hidden = !parts.length;
}

// Cours trouvé en remplissant la fiche : sert à la valeur affichée et au prix de revient vide.
function setPlacementPrice(price, currency) {
  if (!placement) return;
  Object.assign(placement, { price: price ?? null, currency: currency ?? null, searching: false });
  syncHolding();
}

function holdingBody(f) {
  if (!placement || f.account_id === NO_ACCOUNT) return null;
  const account_id = Number(f.account_id);
  if (isUnquoted()) return { account_id, value: cleanDecimal(f.value ?? ""), invested: cleanDecimal(f.invested ?? "") };
  const own = cleanDecimal(f.unit_price ?? "");
  return {
    account_id,
    quantity: cleanDecimal(f.quantity ?? ""),
    unit_price: own ?? placement.price,
    in_euros: own !== null && f.price_currency === "EUR",
  };
}

// --- Choix ---

const assetResult = (a) => ({ ...a, asset: a, place: a.sold_out ? "déjà vendu" : "déjà suivi" });

async function choosePlacement(item) {
  if (!placement) return;
  const form = $("form-asset");
  const { asset } = item;
  clearTimeout(placementTimer);
  placementRun += 1; // une recherche encore en route ne remplace pas la liste où tu as choisi
  showPlacementStatus("");
  Object.assign(placement, { picked: item, asset: asset ?? null, price: null, currency: null, searching: !item.unquoted });
  for (const button of document.querySelectorAll("#placement-results button, #placement-manual button")) {
    button.setAttribute("aria-pressed", String(button.item === item));
  }
  fillRun += 1;
  fillBusy = "";
  autoFields = {};
  typedFields = new Set(["name", ...(item.isin ? ["isin"] : [])]); // le nom choisi dans la liste reste
  form.asset_class.value = item.asset_class;
  form.name.value = item.name ?? "";
  form.ticker.value = item.ticker ?? "";
  form.isin.value = item.isin ?? "";
  form.coingecko_id.value = coinKnown = item.coingecko_id ?? "";
  form.currency.value = asset?.currency ?? (item.asset_class === "crypto" ? "USD" : "EUR"); // D-085
  form.ter.value = "";
  // Pays et secteur d'un choix précédent.
  for (const id of ["asset-geo-list", "asset-sector-list"]) $(id).replaceChildren();
  for (const id of ["asset-geo-model", "asset-sector-model"]) $(id).value = "auto";
  syncGeoModel();
  syncSectorModel();
  form.name.placeholder = item.example ?? "";
  $("asset-ticker-choices").hidden = true;
  showAssetFacts([]);
  showFillResult("", "info");
  syncAssetForm();
  showLogoChoice();
  const first = item.unquoted ? form.name : form.account_id.value ? (isUnquoted() ? form.value : form.quantity) : form.account_id;
  first.focus();
  if (item.unquoted) return first.select();
  if (asset && isUnquoted()) return setPlacementPrice(null, null);
  if (asset) return loadQuote(fillRun);
  runAssetFill(item.coingecko_id ? "coin" : "ticker");
}

// Cours du jour d'un actif déjà suivi, ou d'une crypto.
async function loadQuote(run) {
  const form = $("form-asset");
  const currency = form.currency.value.trim().toUpperCase() || "EUR";
  const coin = form.coingecko_id.value.trim();
  const params = coin ? { coingecko_id: coin, currency } : { ticker: form.ticker.value.trim(), currency };
  let quote = null;
  try {
    quote = await api(`/api/quote?${new URLSearchParams(params)}`);
  } catch {
    // Sans cours, le prix de revient devient obligatoire ; l'actif s'enregistre quand même.
  }
  if (run !== fillRun) return quote;
  setPlacementPrice(quote?.price, quote?.currency);
  return quote;
}

function releaseChips() {
  for (const button of document.querySelectorAll("#placement-manual button")) button.setAttribute("aria-pressed", "false");
}

function forgetChoice() {
  if (!placement?.picked) return;
  fillRun += 1;
  fillBusy = "";
  Object.assign(placement, { picked: null, asset: null, price: null });
  releaseChips();
  showFillResult("", "info");
  layoutAssetForm();
}

// --- Recherche ---

function showPlacementStatus(text, retry = false) {
  $("placement-status").textContent = text;
  $("placement-status").hidden = !text;
  $("placement-retry").hidden = !retry;
}

function showPlacementResults(items) {
  $("placement-results").replaceChildren(...items.map((item) => {
    const button = Object.assign(document.createElement("button"), { type: "button", className: "result", item });
    button.setAttribute("aria-pressed", "false");
    const [name, detail] = ["result-name", "result-detail"].map((className) => Object.assign(document.createElement("span"), { className }));
    name.textContent = name.title = item.name;
    const code = item.ticker ?? (item.coingecko_id ? item.place : null);
    detail.textContent = [...new Set([code, item.asset ? null : FILL_CLASSES[item.asset_class], item.place])].filter(Boolean).join(" · ");
    button.append(name, detail);
    button.addEventListener("click", () => choosePlacement(item));
    return button;
  }));
}

const sameAsset = (item) => (a) => (item.ticker && a.ticker === item.ticker)
  || (item.coingecko_id && a.coingecko_id === item.coingecko_id) || (item.isin && a.isin === item.isin);

// Tes actifs d'abord, tout de suite ; puis ceux des sources, sans répéter les tiens.
async function searchPlacements() {
  const text = $("placement-query").value.trim();
  const run = ++placementRun;
  clearTimeout(placementTimer);
  const wanted = plainText(text);
  const own = wanted.length < 2 ? [] : lists.assets
    .filter((a) => plainText([a.name, a.ticker, a.isin, a.coingecko_id].filter(Boolean).join(" ")).includes(wanted))
    .slice(0, 3).map(assetResult);
  showPlacementResults(own);
  if (text.length < 2) return showPlacementStatus("");
  showPlacementStatus("Recherche…");
  try {
    const found = await api("/api/placements/search", { method: "POST", body: JSON.stringify({ q: text }) });
    if (run !== placementRun) return;
    const items = new Map(own.map((o) => [o.asset, o]));
    for (const item of found) {
      const asset = lists.assets.find(sameAsset(item));
      if (!items.has(asset ?? item)) items.set(asset ?? item, asset ? assetResult(asset) : item);
    }
    showPlacementResults([...items.values()]);
    showPlacementStatus(items.size ? "" : "Rien trouvé sous ce nom. Essaie le code ISIN, sur ton relevé.");
  } catch (err) {
    if (run === placementRun) showPlacementStatus(frenchError(err.message), err.status !== 422);
  }
}

$("placement-query").addEventListener("input", () => {
  forgetChoice();
  showPlacementResults([]);
  showPlacementStatus("");
  clearTimeout(placementTimer);
  placementRun += 1;
  if ($("placement-query").value.trim().length > 2) placementTimer = setTimeout(searchPlacements, 500);
});
// Entrée : premier résultat, ou recherche tout de suite ; jamais l'envoi du formulaire.
$("placement-query").addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.isComposing) return;
  event.preventDefault();
  const first = $("placement-results").querySelector("button");
  if (first) first.click();
  else searchPlacements();
});
$("placement-retry").addEventListener("click", searchPlacements);
$("placement-manual").append(...Object.entries(UNQUOTED).map(([asset_class, { label, name, example }]) => {
  const item = { asset_class, name, example, unquoted: true };
  const button = zoomChip(label, false, () => {
    $("placement-query").value = "";
    showPlacementResults([]);
    showPlacementStatus("");
    choosePlacement(item);
  });
  button.item = item;
  return button;
}));

for (const kind of ["input", "change"]) {
  $("form-asset").addEventListener(kind, (event) => {
    if (["account_id", "quantity", "unit_price", "price_currency", "ticker", "coingecko_id", "currency"].includes(event.target.name)) syncHolding();
  });
}
// La devise vient de Yahoo avec le cours : on l'attend avant d'enregistrer, sinon une action
// américaine serait gardée en euros.
$("dlg-asset").addEventListener("submit", async (event) => {
  if (!placement) return;
  const pending = placement.picked && !placement.asset && fillBusy;
  if (placement.picked && !pending) return;
  event.preventDefault();
  event.stopImmediatePropagation();
  if (!pending) return;
  const run = fillRun;
  await fillPending;
  if ($("dlg-asset").open && run === fillRun) $("form-asset").requestSubmit();
}, true);
// Champ obligatoire replié : ouvert, sinon le navigateur refuse l'envoi sans rien montrer.
$("form-asset").addEventListener("invalid", (event) => {
  if ($("asset-more").contains(event.target)) $("asset-more").open = true;
}, true);
