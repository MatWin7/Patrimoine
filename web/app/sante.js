// --- Santé des données (D-164) ---------------------------------------------------------------
// Ce que le serveur trouve de fragile dans les données déjà enregistrées (sans réseau, sans rien
// modifier). Chaque ligne ouvre ce qui la corrige. La pastille de l'icône du haut compte
// les alertes ; elle est remise à jour à chaque `refresh()`.

const HEALTH_SEVERITY = { alerte: "Alerte", info: "À noter" };

async function refreshDataHealth() {
  renderDataHealth(await api("/api/sante"));
}

function renderDataHealth(data) {
  const badge = $("sante-badge");
  badge.hidden = !data.alerts;
  badge.textContent = data.alerts;
  const link = $("sante-link");
  link.title = data.alerts ? `Santé des données : ${data.alerts} alerte${data.alerts > 1 ? "s" : ""}` : "Santé des données";
  link.setAttribute("aria-label", link.title);

  const summary = $("sante-summary");
  const total = data.points.length;
  summary.hidden = false;
  summary.className = `fill-result ${data.alerts ? "warn" : "ok"}`;
  if (!total) summary.textContent = "Rien à signaler : cours à jour, taux connus, aucune division ni échéance en attente.";
  else if (!data.alerts) summary.textContent = `Aucune alerte, ${data.infos} point${data.infos > 1 ? "s" : ""} à noter.`;
  else summary.textContent = `${data.alerts} alerte${data.alerts > 1 ? "s" : ""} à regarder${data.infos ? `, ${data.infos} point${data.infos > 1 ? "s" : ""} à noter` : ""}.`;
  fillSortable("sante-table", data.points.map((p) => ({ ...p, severity_label: HEALTH_SEVERITY[p.severity] ?? p.severity })), healthRow, "Rien à signaler.");
}

// D'un clic, la fenêtre qui corrige, sans quitter la page : la liste se met à jour ensuite (D-198).
// À défaut (échéance, division, taux), la carte ou l'écran concerné.
function healthFix(p) {
  const operation = lists.operations.find((o) => o.id === p.operation_id);
  if (operation) return smallButton("Corriger", "Ouvrir l'opération", () => openOperationEdit(operation));
  const asset = lists.assets.find((a) => a.id === p.asset_id);
  if (asset) return smallButton("Voir la fiche", "Ouvrir la fiche de l'actif", () => openAsset(asset));
  const account = lists.accounts.find((a) => a.id === p.account_id);
  if (account && p.check === "compte") {
    return smallButton("Vérifier", "Comparer avec le relevé de la banque", () => openReconcile(account).catch((err) => showMessage(err.message, true)));
  }
  if (account) return smallButton(p.check === "vide" ? "Compléter" : "Voir la fiche", "Ouvrir la fiche du compte", () => openAccount(account));
  return smallButton(p.page_label, "Ouvrir l'écran qui corrige", () => goToPage(p.page, () => {
    if (p.card) document.querySelector(`[data-card="${p.card}"]`)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }));
}

function healthRow(p) {
  const tr = document.createElement("tr");
  const action = document.createElement("td");
  action.className = "actions";
  action.append(healthFix(p));
  tr.append(cell(p.severity_label, p.severity === "alerte" ? "warn" : "muted"), clipCell(p.label, "clip"), clipCell(p.subject, "clip"), cell(p.detail, "muted"), action);
  return tr;
}

bindSortable("sante-table", ["rank"]);
