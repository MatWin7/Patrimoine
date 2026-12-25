// --- Santé des données (D-164) ---------------------------------------------------------------
// Ce que le serveur trouve de fragile dans les données déjà enregistrées (sans réseau, sans rien
// modifier). Chaque ligne renvoie à l'écran qui corrige. La pastille de l'icône du haut compte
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

function healthRow(p) {
  const tr = document.createElement("tr");
  const link = document.createElement("a");
  link.className = "link-plain";
  link.href = `#${p.page}`;
  link.textContent = p.page_label;
  // Compte vide (D-195) : la fiche du compte s'ouvre, une fois la page Gérer affichée.
  const account = lists.accounts.find((a) => a.id === p.account_id);
  if (account) {
    link.textContent = "Compléter";
    link.addEventListener("click", () => setTimeout(() => openAccount(account)));
  }
  const action = document.createElement("td");
  action.className = "actions";
  action.append(link);
  tr.append(cell(p.severity_label, p.severity === "alerte" ? "warn" : "muted"), clipCell(p.label, "clip"), clipCell(p.subject, "clip"), cell(p.detail, "muted"), action);
  return tr;
}

bindSortable("sante-table", ["rank"]);
