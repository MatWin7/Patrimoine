// --- Divisions et regroupements d'actions (D-163) -----------------------------------------
// Les opérations restent telles que saisies ; le serveur les lit en actions d'aujourd'hui.
// Propositions : divisions publiées par Yahoo, ou devinées d'après les prix saisis. Rien n'est
// appliqué sans un clic.

let splitsData = { splits: [], proposed: [], probable: [] };

async function refreshSplits() {
  splitsData = await api("/api/splits");
  renderSplits();
}

const assetNameOf = (id) => lists.assets.find((a) => a.id === id)?.name ?? "Actif supprimé";
// « 10 pour 1 », « 1 pour 10 », « 3 pour 2 » (virgule décimale si besoin).
const splitRatio = (s) => `${formatDecimal(s.to_shares)} pour ${formatDecimal(s.from_shares)}`;
const ratioValue = (s) => Number(s.to_shares) / Number(s.from_shares);
const SPLIT_STATES = { appliquee: "Appliquée", ignoree: "Ignorée" };

function renderSplits() {
  // Propositions : celles de Yahoo (datées), puis celles devinées d'après les prix.
  const pending = [
    ...splitsData.proposed.map((s) => ({ ...s, origin: "Yahoo" })),
    ...splitsData.probable.map((p) => ({ ...p, id: null, origin: "Tes prix" })),
  ].map((s) => ({ ...s, asset: assetNameOf(s.asset_id), ratio: ratioValue(s) }));
  $("splits-pending").hidden = !pending.length;
  fillSortable("splits-pending-table", pending, pendingSplitRow, "");

  const rows = splitsData.splits.map((s) => ({
    ...s,
    asset: assetNameOf(s.asset_id),
    ratio: ratioValue(s),
    state: SPLIT_STATES[s.status] ?? s.status,
  }));
  // Titre « Enregistrées » seulement quand des propositions le précèdent.
  $("splits-saved-head").hidden = !pending.length;
  fillSortable("splits-table", rows, splitRow, "Aucune division enregistrée.");
  showRelevant();
}

function pendingSplitRow(s) {
  const tr = document.createElement("tr");
  const date = cell(frDate(s.split_date));
  if (s.origin === "Tes prix") {
    // Date exacte inconnue : tout jour de l'intervalle donne le même calcul.
    date.textContent = `après le ${frDate(s.after)}`;
    date.title = s.before
      ? `Entre ton opération du ${frDate(s.after)} et celle du ${frDate(s.before)}`
      : `Après ton opération du ${frDate(s.after)}`;
  }
  const actions = document.createElement("td");
  actions.className = "actions";
  actions.append(
    smallButton("Appliquer", "Compter les opérations d'avant en actions d'aujourd'hui", () => applyPendingSplit(s)),
    smallButton("Ignorer", "Mon relevé ne compte pas cette division", () => ignorePendingSplit(s), "link"),
  );
  tr.append(assetCell(s.asset), date, cell(splitRatio(s), "num"), cell(s.origin, "muted"), actions);
  return tr;
}

function splitRow(s) {
  const tr = document.createElement("tr");
  const state = cell(s.state, s.status === "ignoree" ? "muted" : "");
  if (s.source === "yahoo") state.title = "Trouvée par Yahoo";
  const actions = document.createElement("td");
  actions.className = "actions";
  if (s.status === "ignoree") {
    actions.append(smallButton("Appliquer", "Compter cette division", () => setSplitStatus(s, "appliquee")));
  } else {
    actions.append(smallButton("Retirer", "Ne plus compter cette division", () => removeSplit(s), "link"));
  }
  tr.append(assetCell(s.asset), cell(frDate(s.split_date)), cell(splitRatio(s), "num"), state, actions);
  return tr;
}

async function splitAction(promise, text) {
  try {
    await promise;
    showMessage(text);
    await refresh();
  } catch (err) {
    showMessage(err.message, true);
  }
}

const postSplit = (body) => api("/api/splits", { method: "POST", body: JSON.stringify(body) });

function applyPendingSplit(s) {
  const text = `Division de ${s.asset} appliquée : quantités et prix d'avant ajustés.`;
  if (s.id) return splitAction(api(`/api/splits/${s.id}`, { method: "PUT", body: JSON.stringify({ status: "appliquee" }) }), text);
  // Devinée : enregistrée au premier jour possible, que l'utilisateur peut corriger ensuite.
  return splitAction(postSplit({ asset_id: s.asset_id, split_date: s.split_date, to_shares: s.to_shares, from_shares: s.from_shares }), text);
}

function ignorePendingSplit(s) {
  const text = "Division ignorée : rien ne change.";
  if (s.id) return splitAction(api(`/api/splits/${s.id}`, { method: "PUT", body: JSON.stringify({ status: "ignoree" }) }), text);
  return splitAction(postSplit({ asset_id: s.asset_id, split_date: s.split_date, to_shares: s.to_shares, from_shares: s.from_shares, status: "ignoree" }), text);
}

function setSplitStatus(s, status) {
  splitAction(api(`/api/splits/${s.id}`, { method: "PUT", body: JSON.stringify({ status }) }), "Division appliquée.");
}

async function removeSplit(s) {
  const detail = "Les opérations d'avant la date reviennent à leur quantité saisie.";
  if (!await askConfirm(`Retirer la division de ${s.asset} du ${frDate(s.split_date)} ?`, { detail, ok: "Retirer" })) return;
  splitAction(api(`/api/splits/${s.id}`, { method: "DELETE" }), "Division retirée.");
}

function openSplit() {
  const form = $("form-split");
  form.reset();
  // Actifs cotés seulement : une valeur saisie (fonds euros, immobilier) n'a pas d'actions.
  const options = lists.assets.filter((a) => !a.manual).map((a) => new Option(a.name, a.id));
  form.asset_id.replaceChildren(...options);
  form.split_date.max = isoDate(new Date());
  openForm($("dlg-split"));
  form.asset_id.focus();
}

$("form-split").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  const body = {
    asset_id: Number(form.asset_id.value),
    split_date: form.split_date.value,
    to_shares: cleanDecimal(form.to_shares.value),
    from_shares: cleanDecimal(form.from_shares.value),
  };
  try {
    await postSplit(body);
    $("dlg-split").close();
    showMessage("Division appliquée : quantités et prix d'avant ajustés.");
    await refresh();
  } catch (err) {
    showMessage(err.message, true);
  }
});

for (const b of document.querySelectorAll('[data-add="split"]')) b.addEventListener("click", () => openSplit());
bindSortable("splits-pending-table", ["ratio"]);
bindSortable("splits-table", ["ratio"]);
