// --- Vérifier un compte avec le relevé de la banque (D-063) -----------------------------
// Rien n'est enregistré par la comparaison ; une correction n'est faite qu'avec ton accord.

let reconcileAccount = null;

function reconcileUrl() {
  return `/api/accounts/${reconcileAccount.id}/reconcile`;
}

async function openReconcile(account) {
  reconcileAccount = account;
  const form = $("form-reconcile");
  form.reset();
  $("dlg-reconcile-title").textContent = `Vérifier « ${account.name} »`;
  $("reconcile-cash-label").textContent = account.kind === "livret" ? "Solde affiché par la banque" : "Espèces affichées par la banque";
  $("reconcile-result").replaceChildren();
  const data = await api(reconcileUrl(), { method: "POST", body: "{}" });
  renderReconcileLines(data.lines);
  openForm($("dlg-reconcile"));
}

function renderReconcileLines(lines) {
  tableRows("reconcile-lines", lines.map((l) => {
    const bank = document.createElement("td");
    bank.className = "num";
    if (l.manual) {
      bank.textContent = "valeur saisie";
      bank.classList.add("muted");
    } else {
      const input = document.createElement("input");
      input.autocomplete = "off";
      input.name = `q-${l.asset_id}`;
      input.inputMode = "decimal";
      input.className = "qty-input";
      input.setAttribute("aria-label", `Quantité de ${l.asset} selon la banque`);
      bank.append(input);
    }
    const gap = document.createElement("td");
    gap.dataset.gap = l.asset_id;
    return rowOf(assetCell(l.asset), cell(formatDecimal(l.app), "num"), bank, gap);
  }), "Aucune ligne sur ce compte : seules les espèces se vérifient.");
}

function reconcileBody(form) {
  const quantities = {};
  for (const input of form.querySelectorAll("input[name^='q-']")) {
    const q = cleanDecimal(input.value);
    if (q !== null) quantities[input.name.slice(2)] = q;
  }
  return { cash: cleanDecimal(form.cash.value), quantities };
}

$("form-reconcile").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const data = await api(reconcileUrl(), { method: "POST", body: JSON.stringify(reconcileBody(event.target)) });
    showReconcile(data);
    formSaved($("dlg-reconcile")); // la comparaison est faite : rien à perdre en fermant
  } catch (err) {
    showMessage(err.message, true);
  }
});

function causesText(causes) {
  return `Causes probables : ${causes.join(", ")}.`;
}

function showReconcile(data) {
  const cur = data.currency;
  for (const l of data.lines) {
    const td = document.querySelector(`[data-gap="${l.asset_id}"]`);
    if (!td) continue;
    td.replaceChildren();
    td.className = "";
    if (!("ok" in l)) continue;
    if (l.ok) {
      td.textContent = "✓";
      td.className = "ok";
      continue;
    }
    td.className = "ko small";
    td.textContent = `${l.gap.startsWith("-") ? "" : "+"}${formatDecimal(l.gap)} `;
    td.title = causesText(l.causes);
    // Achat ou vente oublié : le formulaire « Nouvelle opération » pré-rempli, prix à compléter.
    const type = l.gap.startsWith("-") ? "vente" : "achat";
    td.append(smallButton(`Saisir ${type === "achat" ? "l'achat" : "la vente"}`, td.title, () => prefillOperation(type, l)));
  }
  const out = [];
  const c = data.cash;
  if (c) {
    const p = document.createElement("p");
    if (c.ok) {
      p.className = "ok";
      p.textContent = `✓ Espèces : ${formatDecimal(c.app, cur)}, comme la banque.`;
    } else {
      p.className = "warn";
      p.textContent = `Espèces : ${formatDecimal(c.app, cur)} selon l'app, ${formatDecimal(c.bank, cur)} selon la banque (écart ${formatDecimal(signed(c.gap), cur)}). ${causesText(c.causes)}`;
      p.append(" ", smallButton(correctionLabel(c.correction, cur), "Rien n'est enregistré sans ta confirmation", () => applyCorrection(c.correction)));
    }
    out.push(p);
  }
  const summary = document.createElement("p");
  summary.className = "muted small";
  const checked = data.lines.filter((l) => "ok" in l).length + (c ? 1 : 0);
  summary.textContent = !checked
    ? "Rien à comparer : saisis au moins un chiffre de ta banque."
    : data.ok ? "Tout concorde avec ta banque." : "Survole un écart pour ses causes probables. Si l'écart vient d'une opération oubliée, saisis-la plutôt qu'une correction : l'historique restera juste.";
  out.push(summary);
  $("reconcile-result").replaceChildren(...out);
}

function correctionLabel(fix, cur) {
  const amount = formatDecimal(fix.amount, cur);
  return { solde: `Prendre ${amount} comme solde`, versement: `Enregistrer un versement de ${amount}`, frais: `Enregistrer ${amount} de frais` }[fix.kind];
}

async function applyCorrection(fix) {
  const account = reconcileAccount;
  const cur = account.currency;
  if (!await askConfirm(`${correctionLabel(fix, cur)} sur « ${account.name} », à la date d'aujourd'hui ?`, { ok: "Appliquer", danger: false })) return;
  try {
    if (fix.kind === "solde") {
      const body = { name: account.name, kind: account.kind, institution: account.institution, currency: cur, cash: fix.amount, opened_on: account.opened_on, deposits_before: "0" };
      await api(`/api/accounts/${account.id}`, { method: "PATCH", body: JSON.stringify(body) });
    } else {
      const body = { account_id: account.id, op_date: isoDate(new Date()), op_type: fix.kind, amount: fix.amount, note: "Correction après vérification avec la banque" };
      await api("/api/operations", { method: "POST", body: JSON.stringify(body) });
    }
    showMessage("Correction enregistrée.");
    await refresh();
    reconcileAccount = lists.accounts.find((a) => a.id === account.id) ?? account;
    $("form-reconcile").requestSubmit(); // nouvelle comparaison avec les mêmes chiffres
  } catch (err) {
    showMessage(err.message, true);
  }
}

function prefillOperation(type, line) {
  const asset = lists.assets.find((a) => a.id === line.asset_id);
  if (type === "achat" && !acceptsAsset(reconcileAccount, asset)) {
    showMessage(`« ${asset.name} » ne peut pas être sur « ${reconcileAccount.name} » : corrige d'abord ses opérations dans Positions.`, true);
    return;
  }
  $("dlg-reconcile").close();
  const form = newOperation;
  offerAll(form);
  form.op_type.value = type;
  form.account_id.value = reconcileAccount.id;
  form.asset_id.value = line.asset_id;
  form.quantity.value = line.gap.replace("-", "").replace(".", ",");
  form.op_date.value = isoDate(new Date());
  syncOperationForm(form);
  // « Vérifier » s'ouvre depuis « Comptes et actifs » ou Santé : le formulaire est dans « Opérations ».
  goToPage("gerer", () => {
    form.scrollIntoView({ behavior: "smooth", block: "center" });
    form.unit_price.focus({ preventScroll: true });
  });
  showMessage(`Complète la date et le prix de ${type === "achat" ? "l'achat" : "la vente"} d'après ton relevé.`, "info");
}

let presetAsset = {};

// Sans argument : « Ajouter un placement » (D-196, placement.js). `asset` : le modifier. `preset` :
// champs pré-remplis d'un nouvel actif (inconnu d'un relevé importé), sans quantité à donner.
function openAsset(asset = null, preset = null) {
  const form = $("form-asset");
  form.dataset.id = asset?.id ?? "";
  const { hint, ...fields } = preset ?? {};
  fillForm(form, asset, { asset_class: "etf", currency: "EUR", ...fields });
  presetAsset = fields; // champs du relevé : gardés visibles même hors de la classe
  openPlacementMode(!asset && !preset);
  $("asset-ticker-choices").hidden = true;
  showFillResult("", "info");
  // Un seul champ ticker ou ISIN (D-156) : sans ticker, l'ISIN enregistré s'y affiche ; avec
  // un ticker, l'ISIN se lit au survol.
  if (!form.ticker.value && form.isin.value) form.ticker.value = form.isin.value;
  form.ticker.title = form.isin.value && form.ticker.value !== form.isin.value ? `ISIN : ${form.isin.value}` : "";
  checkTickerField();
  // Actif créé depuis un relevé : rappel de la devise à respecter (D-071).
  $("asset-currency-hint").hidden = !hint;
  $("asset-currency-hint").textContent = hint ?? "";
  // Catégories déjà utilisées, proposées à la saisie (D-061).
  const used = [...new Set(lists.assets.map((a) => a.category).filter(Boolean))].sort((x, y) => x.localeCompare(y, "fr"));
  $("category-list").replaceChildren(...used.map((c) => Object.assign(document.createElement("option"), { value: c })));
  showPickedColor();
  syncAssetForm();
  openAssetFacts(asset); // repères (D-172)
  openAssetLogo(); // logo ou initiales (D-173)
  openAssetGeo(form.dataset.id); // répartition par pays (D-156), chargée sans bloquer
  $("dlg-asset-title").textContent = asset ? `Modifier « ${asset.name} »` : preset ? "Ajouter un actif" : "Ajouter un placement";
  openForm($("dlg-asset"));
  // Actif d'un relevé : cours et repères cherchés tout de suite, ses champs passent avant Yahoo.
  if (preset && !asset) {
    typedFields = new Set(Object.keys(fields).filter((name) => fields[name]));
    if (fields.coingecko_id) runAssetFill("coin");
    else if (form.ticker.value) runAssetFill("ticker");
  }
}

// Une ligne sous le formulaire, quand elle change ce que tu fais (R2 de l'audit, D-196).
const NO_TICKER = "Sans ticker, sa valeur se saisit à la main : bouton « Valeur » dans « Gérer ».";
const ASSET_HELP = {
  fonds: NO_TICKER, obligation: NO_TICKER, scpi: NO_TICKER, or: NO_TICKER, autre: NO_TICKER,
  fonds_euros: "Pas de cours public : sa valeur se saisit à la main, bouton « Valeur » dans « Gérer ».",
  immobilier: "Pas de cours public : sa valeur se saisit à la main, sans déduire de dette.",
};

function showAssetHelp() {
  const form = $("form-asset");
  const asset = lists.assets.find((a) => String(a.id) === form.dataset.id);
  const changed = (name) => asset && form[name].value.trim().toUpperCase() !== (asset[name] ?? "");
  const notes = [];
  if (asset?.ticker && changed("ticker")) notes.push("Les cours gardés de l'ancien ticker seront effacés.");
  if (changed("currency")) notes.push("Ses opérations seront converties au taux BCE de leur jour.");
  if (!notes.length && !placement && isUnquoted()) notes.push(ASSET_HELP[form.asset_class.value] ?? "");
  $("asset-help").textContent = notes.join(" ");
  $("asset-help").hidden = !$("asset-help").textContent;
}
for (const name of ["ticker", "coingecko_id", "currency"]) $("form-asset")[name].addEventListener("input", showAssetHelp);

// Classe choisie : seuls les champs utiles s'affichent ; ticker ou id obligatoire si coté.
function syncAssetForm() {
  const form = $("form-asset");
  const cls = form.asset_class.value;
  const stored = lists.assets.find((a) => String(a.id) === form.dataset.id) ?? placement?.asset ?? presetAsset;
  syncFieldsFor(form, cls, stored);
  const crypto = cls === "crypto";
  form.ticker.required = cls === "action" || cls === "etf";
  form.coingecko_id.required = crypto;
  $("asset-coin-label").textContent = crypto ? "Nom ou symbole" : "Id CoinGecko";
  $("asset-ticker-label").textContent = crypto ? "Ticker Yahoo" : "Ticker ou ISIN";
  form.querySelector("[data-crypto-tip]").hidden = !crypto;
  form.querySelector("[data-ticker-tip]").hidden = crypto;
  form.ticker.placeholder = crypto ? "auto, ex. BTC-EUR" : "ex. CW8.PA";
  checkTickerField();
  layoutAssetForm();
  syncHolding();
  showAssetHelp();
}
$("form-asset").asset_class.addEventListener("change", () => {
  // Nouvel actif crypto : coté en dollars par défaut (D-085), modifiable.
  const form = $("form-asset");
  if (!form.dataset.id && form.asset_class.value === "crypto" && form.currency.value === "EUR") form.currency.value = "USD";
  syncAssetForm();
});

// Pastille à côté du choix de couleur : la couleur choisie, ou celle donnée automatiquement.
function showPickedColor() {
  const form = $("form-asset");
  const asset = lists.assets.find((a) => String(a.id) === form.dataset.id);
  $("asset-color-dot").style.background = form.color.value
    ? css(PALETTE[Number(form.color.value) - 1])
    : asset && !asset.color ? partColor("ligne", asset.name) : otherColor();
}
$("form-asset").color.addEventListener("change", showPickedColor);

// Branche un formulaire de fenêtre : POST si nouveau, PATCH sinon ; toBody nettoie les champs.
// `path` peut être une fonction, appelée à l'envoi.
function bindDialogForm(formId, dialogId, path, noun, toBody, force = false, after = null) {
  const form = $(formId);
  let sending = false; // un double clic n'enregistre pas deux fois
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (sending) return;
    const id = form.dataset.id;
    const button = form.querySelector("button[type=submit]");
    sending = true;
    button.setAttribute("aria-busy", "true");
    try {
      const target = typeof path === "function" ? path() : path;
      const saved = await api(id ? `${target}/${id}` : target, {
        method: id ? "PATCH" : "POST",
        body: JSON.stringify(toBody(Object.fromEntries(new FormData(form)))),
      }).finally(() => {
        sending = false;
        button.removeAttribute("aria-busy");
      });
      $(dialogId).close();
      // Suite facultative (logo) : son échec ne dit pas que l'actif n'est pas enregistré.
      const failed = await after?.(saved.id).catch((err) => err.message);
      if (failed) showMessage(`${noun} enregistré, mais pas son logo : ${failed}`, true);
      else showMessage(`${noun} ${id ? "modifié" : "ajouté"}.`);
      await refresh(force); // nouveau ticker : cours rechargé tout de suite
    } catch (err) {
      showMessage(err.message, true);
    }
  });
}

bindDialogForm("form-account", "dlg-account", "/api/accounts", "Compte", (f) => ({
  name: f.name,
  kind: f.kind,
  institution: orNull(f.institution),
  currency: f.currency,
  // Un seul des deux champs compte selon le type (D-075) ; l'autre part à zéro. Portefeuille
  // personnel : espèces à zéro, sauf un solde déjà saisi (champ resté visible).
  cash: CASH_ENTERED.includes(f.kind) && !$("form-account").querySelector("[data-kind=cash]").hidden ? cleanDecimal(f.cash) ?? "0" : "0",
  custody: f.kind === "crypto" ? f.custody || null : null,
  abroad: f.abroad === "on" && !$("account-abroad").hidden,
  opened_on: f.opened_on || null,
  deposits_before: f.kind in DEPOSITS_WHY ? cleanDecimal(f.deposits_before) ?? "0" : "0",
}));

// Actif déjà suivi, choisi dans « Ajouter un placement » : seule la quantité s'enregistre.
const assetPath = () => (placement?.asset ? `/api/assets/${placement.asset.id}/holding` : "/api/assets");
bindDialogForm("form-asset", "dlg-asset", assetPath, "Placement", (f) => (placement?.asset ? holdingBody(f) : {
  name: f.name,
  asset_class: f.asset_class,
  // Un ISIN laissé dans le champ ticker (actif sans cours) est enregistré comme ISIN.
  isin: ISIN_RE.test(f.ticker.trim().toUpperCase()) ? f.ticker.trim().toUpperCase() : orNull(f.isin),
  ticker: ISIN_RE.test(f.ticker.trim().toUpperCase()) ? null : orNull(f.ticker),
  coingecko_id: orNull(f.coingecko_id),
  currency: f.currency,
  color: f.color ? Number(f.color) : null,
  ter: cleanDecimal(f.ter),
  category: orNull(f.category),
  countries: assetGeoBody(),
  sectors: assetSectorBody(),
  ...(placement && { holding: holdingBody(f) }),
}), true, async (id) => (placement?.asset ? null : saveAssetLogo(id))); // défini dans logos.js, chargé après

// Compte ou actif avec des opérations (D-074) : une fenêtre d'avertissement demande d'abord
// de les déplacer vers un autre compte ou actif de même devise, ou de les supprimer aussi.
// Le serveur fait une sauvegarde de la base juste avant.
let deleting = null;

function openDelete(path, item, label, noun) {
  const isAccount = path === "/api/accounts";
  const ops = lists.operations.filter((op) => (isAccount ? op.account_id : op.asset_id) === item.id);
  // Transferts reçus d'un autre compte (D-085) : comptés à part, ils restent au départ.
  const received = isAccount ? lists.operations.filter((op) => op.to_account_id === item.id) : [];
  const plans = recurring.items.filter((r) => (isAccount ? r.account_id : r.asset_id) === item.id).length;
  deleting = { path, item, label, noun, count: ops.length };
  const form = $("form-delete");
  form.reset();
  const all = [...ops, ...received];
  const dates = all.map((op) => op.op_date).sort();
  const n = new Set(ops.map((op) => op.account_id)).size;
  const plural = (k, word) => `${k} ${word}${k > 1 ? "s" : ""}`;
  const counted = [ops.length && plural(ops.length, "opération"), received.length && `${plural(received.length, "transfert")} reçu${received.length > 1 ? "s" : ""}`].filter(Boolean).join(" et ");
  const where = isAccount ? "" : ` dans ${n} compte${n > 1 ? "s" : ""}`;
  const when = dates[0] === dates.at(-1) ? `le ${frDate(dates[0])}` : `du ${frDate(dates[0])} au ${frDate(dates.at(-1))}`;
  $("dlg-delete-title").textContent = `Supprimer « ${label} »`;
  $("delete-warning").textContent = `Attention : ${isAccount ? "ce compte" : "cet actif"} a ${counted}${where}, ${when}${plans ? `, et ${plannedText(plans)}` : ""}. Sa suppression est définitive : choisis ce que deviennent ses opérations.`;
  // Arrivées possibles seulement (D-189) : le compte doit admettre chaque actif déplacé.
  const moved = isAccount ? lists.assets.filter((a) => ops.some((op) => op.asset_id === a.id)) : [];
  const holders = isAccount ? [] : lists.accounts.filter((a) => ops.some((op) => op.account_id === a.id));
  const fits = (x) => (isAccount ? moved.every((a) => acceptsAsset(x, a)) : holders.every((a) => acceptsAsset(a, x)));
  const others = (isAccount ? lists.accounts : lists.assets).filter((x) => x.id !== item.id && x.currency === item.currency && fits(x));
  form.vers.replaceChildren(...others.map((x) => new Option(isAccount ? x.name : assetLabel(x), x.id)));
  const move = form.querySelector('input[value="deplacer"]');
  move.disabled = form.vers.disabled = !others.length;
  $("delete-move-text").textContent = others.length
    ? `Les déplacer${plans ? ", avec les achats programmés," : ""} vers`
    : `Les déplacer : aucun autre ${isAccount ? "compte" : "actif"} en ${item.currency} ne convient`;
  const kept = received.length ? `${ops.length ? ", " : ""}transferts reçus gardés en « Hors de l'app »` : "";
  $("delete-drop-text").textContent = `Les supprimer aussi (${ops.length ? plural(ops.length, "opération") : ""}${plans ? ` et ${plannedText(plans)}` : ""}${kept})`;
  $("delete-note").textContent = `${isAccount ? "Les positions, les espèces et l'historique" : "Les positions et l'historique"} sont recalculés. Une sauvegarde de la base est faite juste avant (dossier sauvegardes des données).`;
  syncDeleteForm();
  $("dlg-delete").showModal();
}

const plannedText = (n) => `${n} achat${n > 1 ? "s" : ""} programmé${n > 1 ? "s" : ""}`;

function syncDeleteForm() {
  const form = $("form-delete");
  const mode = form.mode.value;
  const submit = form.querySelector('button[type="submit"]');
  submit.disabled = !mode;
  const { label, count } = deleting;
  submit.textContent = mode === "deplacer"
    ? `Déplacer puis supprimer « ${label} »`
    : mode === "supprimer" ? `Supprimer « ${label} »${count ? ` et ${count} opération${count > 1 ? "s" : ""}` : ""}` : "Supprimer";
}
$("form-delete").addEventListener("change", syncDeleteForm);
$("form-delete").querySelector("[data-cancel]").addEventListener("click", () => $("dlg-delete").close());
$("form-delete").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  const { path, item, noun } = deleting;
  const params = new URLSearchParams({ operations: form.mode.value });
  if (form.mode.value === "deplacer") params.set("vers", form.vers.value);
  try {
    await api(`${path}/${item.id}?${params}`, { method: "DELETE" });
    $("dlg-delete").close();
    showMessage(form.mode.value === "deplacer" ? `${noun} supprimé, opérations déplacées.` : `${noun} et opérations supprimés.`);
    await refresh();
  } catch (err) {
    showMessage(err.message, true);
  }
});

async function deleteItem(path, item, label, noun) {
  const isAccount = path === "/api/accounts";
  const used = lists.operations.some((op) => (isAccount ? op.account_id : op.asset_id) === item.id
    || (isAccount && op.to_account_id === item.id));
  if (used) return openDelete(path, item, label, noun);
  if (!await askConfirm(`Supprimer « ${label} » ?`)) return;
  try {
    await api(`${path}/${item.id}`, { method: "DELETE" });
    showMessage(`${noun} supprimé.`);
    await refresh();
  } catch (err) {
    showMessage(err.message, true);
  }
}

document.querySelector('[data-add="account"]').addEventListener("click", () => openAccount());
document.querySelector('[data-add="asset"]').addEventListener("click", () => openAsset());
// Croix ✕ et « Annuler » ferment la fenêtre (Échap aussi, nativement). Jamais un clic à côté : il
// ferait perdre la saisie par erreur (D-192).
for (const dialog of document.querySelectorAll("dialog.form-dialog")) {
  // La croix demande avant de perdre une saisie commencée (D-195), pas « Annuler ».
  for (const close of dialog.querySelectorAll("[data-close]")) close.addEventListener("click", () => (close.classList.contains("icon") ? leaveForm(dialog) : dialog.close()));
}

makeReorderable($("accounts-list"), "tr[data-id]", ".drag-handle", (rows, moved) => saveOrder("accounts", rows, moved));
makeReorderable($("assets-list"), "tr[data-id]", ".drag-handle", (rows, moved) => saveOrder("assets", rows, moved));
bindSortable("income-lines-table", ["total", "last_12m", "yield_pct", "withheld"]);
bindSortable("income-calendar-table", [...Array.from({ length: 12 }, (_, i) => `m${i}`), "total"]);
bindSortable("income-years-table", ["year", "dividends", "fees"]);
bindSortable("placements-table", ["capital", "rate_today_pct", "realized_pct", "income_12m", "estimated", "current_value"]);
bindSortable("idle-table", ["held", "value", "share_pct"]);
bindSortable("rewards-recent-table", ["quantity", "value"]);
bindSortable("ter-lines-table", ["value", "ter", "first_year", "over_years"]);
bindSortable("target-table", ["value", "weight_pct", "target", "current_pct", "target_pct", "gap", "buy"]);
bindSortable("tax-pea-table", ["deposits", "used_pct", "remaining"]);
bindSortable("tax-av-table", ["remaining", "value", "gains", "tax_free", "exit_tax"]);
bindSortable("tax-av-buybacks-table", ["amount", "gain"]);
bindSortable("tax-per-table", ["deposits", "deposits_year", "value", "gains", "tax", "net"]);
bindSortable("tax-cto-table", ["gains", "losses", "dividends", "tax"]);
bindSortable("tax-sales-table", ["proceeds", "cost", "gain_eur"]);
bindSortable("tax-pea-sales-table", ["proceeds", "cost", "gain_eur"]);
bindSortable("tax-crypto-table", ["portfolio_value", "gross", "fees", "acquisition", "fraction", "gain"]);
bindSortable("tax-foreign-table", []);

async function checkHealth() {
  // Le point n'apparaît qu'en cas de problème (serveur arrêté page ouverte, base illisible) :
  // rouge, texte au survol. Vérifié toutes les minutes.
  const el = $("health");
  let text = "";
  try {
    const data = await api("/api/health");
    if (data.status !== "ok") text = `Serveur ${data.status}`;
    // Numéro de l'app (D-121), à citer dans un signalement ; suit une mise à jour sans recharger.
    if (data.version) $("app-version").textContent = `Version ${data.version}`;
  } catch (err) {
    text = "Serveur injoignable";
  }
  el.hidden = !text;
  el.className = "status-dot ko";
  el.title = text;
  el.firstElementChild.textContent = text;
}
// Fiche remplie d'après son ticker ou son ISIN (D-083, D-155), dès la saisie (D-172). Ticker : nom, devise, classe et place viennent de Yahoo (/api/tickers/info) ; ISIN :
// table locale, sinon Yahoo, et un clic sur une cotation complète la fiche de la même façon.
// Seul l'identifiant part, jamais un montant.
const ISIN_RE = /^[A-Z]{2}[A-Z0-9]{9}[0-9]$/;
const FILL_CLASSES = { etf: "ETF", action: "Action", fonds: "Fonds", crypto: "Crypto" };

// `retry` : la source n'a pas répondu, « Réessayer » relance la même recherche.
function showFillResult(text, kind, retry = false) {
  $("asset-retry").hidden = !retry;
  const el = $("asset-fill-result");
  el.textContent = text;
  el.className = `wide filter-banner fill-result ${kind}`;
  el.hidden = !text;
}

// Un ISIN dans ce champ ne fait pas de ticker : refusé à l'envoi quand le cours est obligatoire
// (action, ETF) ; ailleurs (fonds non coté, SCPI...), il est enregistré comme ISIN (D-156).
function checkTickerField() {
  const field = $("form-asset").ticker;
  field.setCustomValidity(field.required && ISIN_RE.test(field.value.trim().toUpperCase())
    ? "Choisis une cotation dans la liste : le cours a besoin de son ticker." : "");
}
$("form-asset").ticker.addEventListener("input", checkTickerField);

// Complète la fiche d'après un ticker. Un champ que tu as saisi n'est jamais remplacé (D-172) ;
// `run` : numéro de la recherche, une réponse dépassée est ignorée.
async function fillFromTicker(ticker, isin, run) {
  const form = $("form-asset");
  const info = await api(`/api/tickers/info?${new URLSearchParams({ ticker })}`);
  if (run !== fillRun) return;
  const missing = [];
  const kept = [];
  form.ticker.value = info.ticker;
  checkTickerField();
  if (info.name && canFill("name")) autoFill("name", info.name);
  if (!form.name.value.trim()) missing.push("nom");
  if (!info.currency) {
    missing.push("devise");
  } else if (!typedFields.has("currency")) {
    form.currency.value = info.currency;
  } else if (form.currency.value.trim().toUpperCase() !== info.currency) {
    kept.push(`ta devise est gardée, mais Yahoo cote en ${info.currency}`);
  }
  if (!info.asset_class) {
    missing.push("classe");
  } else if (!typedFields.has("asset_class")) {
    if (form.asset_class.value !== info.asset_class) {
      form.asset_class.value = info.asset_class;
      syncAssetForm();
    }
  } else if (form.asset_class.value !== info.asset_class) {
    kept.push(`ta classe est gardée, Yahoo dit ${FILL_CLASSES[info.asset_class]}`);
  }
  // ISIN (champ caché, D-156) : celui saisi dans le champ, sinon celui de la table locale. Celui
  // d'une recherche précédente ne reste pas sur un autre ticker.
  if (isin) autoFill("isin", isin);
  else if (canFill("isin")) autoFill("isin", info.isin ?? "");
  fillSectorFromYahoo(info.sector); // secteur d'une action (D-159), si la fiche n'en a pas d'autre
  showAssetFacts(quoteFacts(info.facts));
  setPlacementPrice(info.price, info.currency);
  const place = info.exchange ? ` (${info.exchange})` : "";
  const text = [
    info.price ? `Cours trouvé : ${priceText(info.price, info.currency)}${place}.` : "Titre trouvé, sans cours récent.",
    kept.length ? `Attention : ${kept.join(" ; ")}.` : "",
    missing.length ? `Non trouvé chez Yahoo : ${missing.join(", ")}. À saisir toi-même.` : "",
  ].filter(Boolean).join(" ");
  const kind = kept.length || !info.price ? "warn" : missing.length ? "info" : "ok";
  // À l'ajout, le cours s'affiche déjà sous la quantité.
  if (missing.length && placement) $("asset-more").open = true;
  showFillResult(placement && kind === "ok" ? "" : text, kind);
}

// Ticker ou ISIN saisi : fiche du titre ; plusieurs cotations d'un ISIN se choisissent.
async function fillFromYahoo(value, run) {
  const form = $("form-asset");
  if (!ISIN_RE.test(value)) return fillFromTicker(value, "", run);
  const currency = form.currency.value.trim().toUpperCase() || "EUR";
  const data = await api(`/api/tickers?${new URLSearchParams({ isin: value, currency })}`);
  if (run !== fillRun) return;
  if (data.quotes.length === 1) return fillFromTicker(data.quotes[0].ticker, value, run);
  if (!data.quotes.length) {
    setPlacementPrice(null, null);
    showFillResult("Aucune cotation trouvée chez Yahoo pour cet ISIN. Saisis le ticker à la main.", "ko");
    return;
  }
  showFillResult("Plusieurs cotations trouvées : choisis celle que tu suis.", "info");
  const box = $("asset-ticker-choices");
  box.replaceChildren(...data.quotes.map((q) => chipButton(
    `${q.ticker} · ${q.currency}${q.price ? ` · ${priceText(q.price, q.currency)}` : ""}`,
    false,
    async () => {
      box.hidden = true;
      const chosen = ++fillRun;
      try {
        await fillFromTicker(q.ticker, value, chosen);
      } catch (err) {
        if (chosen === fillRun) showFillResult(frenchError(err.message), "ko", true);
      }
    },
  )));
  box.hidden = false;
}

$("refresh-prices").addEventListener("click", async () => {
  const button = $("refresh-prices"); // event.target peut être la flèche à l'intérieur
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  try {
    await refresh(true);
  } catch (err) {
    showMessage(err.message, true);
  } finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
});
