// --- Dividendes à valider (D-171) ---------------------------------------------------------
// Publiés par Yahoo avec l'historique des cours ; le serveur calcule la part de chaque compte.
// Montant et date se corrigent d'après le relevé. Rien n'est enregistré sans un clic.

let dividendsText = null; // dernière réponse : inchangée, le tableau garde ce qui est en cours de saisie

const dividendKey = (p) => `${p.asset_id}-${p.account_id}-${p.ex_date}`;
const dividendCount = (n) => `${n} dividende${n > 1 ? "s" : ""}`;
const dividendInput = (p, field) => $("dividends-table").querySelector(`[data-key="${dividendKey(p)}-${field}"]`);

async function refreshDividends() {
  const data = await api("/api/dividends");
  const text = JSON.stringify(data);
  if (text === dividendsText) return;
  dividendsText = text;
  const count = data.pending.length;
  const badge = $("dividends-badge");
  badge.hidden = $("card-dividends").hidden = !count;
  badge.textContent = count;
  badge.title = `${dividendCount(count)} à valider`;
  const ready = data.pending.filter((p) => !p.split_pending);
  $("dividends-confirm-all").disabled = !ready.length;
  $("dividends-confirm-all").onclick = () => confirmAllDividends(ready);
  $("dividends-skip-all").onclick = () => skipAllDividends(data.pending);
  $("dividends-restore").hidden = !data.skipped;
  $("dividends-restore").textContent = `Revoir ${data.skipped} ignoré${data.skipped > 1 ? "s" : ""}`;
  fillSortable("dividends-table", data.pending, dividendRow, "Aucun dividende à valider.");
}

function dividendRow(p) {
  const tr = document.createElement("tr");
  const input = (field, value, label, attrs = {}) => {
    const el = document.createElement("input");
    Object.assign(el, { autocomplete: "off", value, disabled: p.split_pending, ...attrs });
    el.dataset.key = `${dividendKey(p)}-${field}`;
    el.setAttribute("aria-label", `${label}, ${p.asset}`);
    const td = document.createElement("td");
    td.append(el);
    return [td, el];
  };
  const gross = p.amount?.replace(".", ",") ?? "";
  const [dateTd] = input("date", p.ex_date, "Versé le", { type: "date", min: p.ex_date, max: isoDate(new Date()) });
  const [amountTd, amountIn] = input("amount", gross, "Montant reçu", { inputMode: "decimal", placeholder: "montant" });
  const [taxTd, taxIn] = input("tax", "", "Impôt retenu", { inputMode: "decimal", placeholder: "0" });
  // Impôt saisi : le montant reçu devient le brut moins l'impôt, tant qu'il n'a pas été corrigé.
  let proposed = gross;
  taxIn.addEventListener("input", () => {
    if (!p.amount || amountIn.value !== proposed) return;
    const net = Number(p.amount) - Number(cleanDecimal(taxIn.value) ?? 0);
    amountIn.value = proposed = net > 0 ? net.toFixed(2).replace(".", ",") : gross;
  });

  const asset = clipCell(p.asset, "clip");
  const detail = document.createElement("span");
  detail.className = "muted small block";
  const unit = p.currency === "EUR" ? "" : ` · en ${p.currency}`; // devise de l'opération
  detail.textContent = p.split_pending ? "Division à régler d'abord dans Gérer" : p.account + unit;
  asset.append(detail);
  const actions = document.createElement("td");
  actions.className = "actions";
  const ok = smallButton("Valider", "Enregistrer ce dividende", () => confirmDividends([p]));
  ok.disabled = p.split_pending;
  actions.append(ok, smallButton("Ignorer", "Je n'ai pas reçu ce dividende", () => skipDividends([p]), "link"));
  tr.append(
    cell(frDate(p.ex_date)),
    asset,
    cell(formatDecimal(p.per_share, p.per_share_currency), "num"),
    cell(qtyText(p.quantity), "num"),
    dateTd,
    amountTd,
    taxTd,
    actions,
  );
  return tr;
}

async function dividendAction(path, body, text) {
  try {
    await api(path, { method: "POST", body: JSON.stringify(body) });
    showMessage(text);
    await refresh();
  } catch (err) {
    showMessage(err.message, true);
  }
}

function confirmDividends(list) {
  const items = list.map((p) => ({
    asset_id: p.asset_id,
    account_id: p.account_id,
    ex_date: p.ex_date,
    op_date: dividendInput(p, "date").value,
    amount: cleanDecimal(dividendInput(p, "amount").value),
    tax_withheld: cleanDecimal(dividendInput(p, "tax").value),
  }));
  const missing = items.findIndex((i) => !i.amount || !i.op_date);
  if (missing >= 0) {
    showMessage(`Indique le montant reçu et la date pour ${list[missing].asset}.`, true);
    return;
  }
  dividendAction("/api/dividends/confirm", { items }, items.length > 1 ? `${dividendCount(items.length)} enregistrés.` : `Dividende de ${list[0].asset} enregistré.`);
}

const skipDividends = (list) =>
  dividendAction(
    "/api/dividends/skip",
    { items: list.map(({ asset_id, account_id, ex_date }) => ({ asset_id, account_id, ex_date })) },
    list.length > 1 ? `${dividendCount(list.length)} ignorés.` : "Dividende ignoré.",
  );

async function confirmAllDividends(list) {
  const detail = "Montants bruts, sauf ceux que tu as corrigés. Chacun reste modifiable dans « Gérer ».";
  if (await askConfirm(`Enregistrer ${dividendCount(list.length)} ?`, { detail, ok: "Tout valider" })) confirmDividends(list);
}

async function skipAllDividends(list) {
  const detail = "Rien n'est enregistré. « Revoir les ignorés » les fera revenir.";
  if (await askConfirm(`Ignorer ${dividendCount(list.length)} ?`, { detail, ok: "Tout ignorer" })) skipDividends(list);
}

$("dividends-restore").addEventListener("click", async () => {
  try {
    const { count } = await api("/api/dividends/skipped", { method: "DELETE" });
    showMessage(`${dividendCount(count)} à revoir.`);
    await refreshDividends();
  } catch (err) {
    showMessage(err.message, true);
  }
});
bindSortable("dividends-table", ["per_share", "quantity", "amount"]);
