// --- Filtre de lignes (D-069) : réglé dans Vue d'ensemble, groupé par compte puis par actif ;
// Vue d'ensemble, Performance, Calendrier, Comparaison et Projection le suivent, avec un
// bandeau qui le rappelle. Positions, Gérer, Revenus, Allocation cible et Fiscalité restent
// complets : le patrimoine réel n'est jamais amputé sans le dire.
// Exclure plutôt que choisir : une ligne achetée plus tard est comptée d'office.
const FILTER_KEY = "filtre";
const lineFilter = { lines: [], accounts: [], ...loadPref(FILTER_KEY, {}) };
const lineKey = (accountId, assetId) => `${accountId}-${assetId}`;

function saveFilter() {
  savePref(FILTER_KEY, lineFilter);
}

// Lignes connues : chaque couple (compte, actif) qui a au moins une opération, par compte.
// Un transfert vers un compte de l'app (D-085) compte aussi pour le compte d'arrivée : sans
// cela, un wallet qui n'a reçu que des titres importés n'apparaissait pas dans le filtre.
function filterGroups() {
  const pairs = new Map();
  for (const op of lists.operations) {
    if (!op.asset_id) continue;
    pairs.set(lineKey(op.account_id, op.asset_id), op);
    if (op.to_account_id) pairs.set(lineKey(op.to_account_id, op.asset_id), op);
  }
  // Comptes et actifs dans l'ordre choisi dans « Gérer » (D-070), déjà celui de l'API.
  return lists.accounts.map((account) => ({
    account,
    lines: lists.assets
      .filter((asset) => pairs.has(lineKey(account.id, asset.id)))
      .map((asset) => ({ key: lineKey(account.id, asset.id), asset })),
  })).filter((g) => g.lines.length || Number(g.account.cash));
}

// Oublie les comptes et lignes supprimés depuis, et reprend l'ancien filtre par actif.
function cleanFilter() {
  const groups = filterGroups();
  const keys = new Set(groups.flatMap((g) => g.lines.map((l) => l.key)));
  const ids = new Set(groups.map((g) => g.account.id));
  if (perf.hidden.length) {
    for (const g of groups) for (const l of g.lines) if (perf.hidden.includes(l.asset.id)) lineFilter.lines.push(l.key);
    perf.hidden = [];
    savePerf();
  }
  const lines = [...new Set(lineFilter.lines.filter((k) => keys.has(k)))];
  const accounts = lineFilter.accounts.filter((id) => ids.has(id));
  if (lines.length !== lineFilter.lines.length || accounts.length !== lineFilter.accounts.length) {
    Object.assign(lineFilter, { lines, accounts });
    saveFilter();
  }
  return groups;
}

const filterActive = () => lineFilter.lines.length > 0 || lineFilter.accounts.length > 0;

// Lignes retirées et périmètre choisi (D-197), pour toute route qui les suit.
function addExclude(params) {
  params.set("scope", totalScope.scope);
  for (const key of lineFilter.lines) params.append("exclude_line", key);
  for (const id of lineFilter.accounts) params.append("exclude_account", id);
  return params;
}

// Ce qui est laissé de côté, en clair : « PEA (compte entier), ETF Monde (CTO) ».
function filterSummary() {
  const accounts = new Map(lists.accounts.map((a) => [a.id, a.name]));
  const assets = new Map(lists.assets.map((a) => [a.id, a.name]));
  return [
    ...lineFilter.accounts.map((id) => `${accounts.get(id)} (compte entier)`),
    ...lineFilter.lines.map((k) => {
      const [acc, asset] = k.split("-").map(Number);
      return `${assets.get(asset)} (${accounts.get(acc)})`;
    }),
  ].join(", ");
}

function setFilter(update) {
  Object.assign(lineFilter, update);
  saveFilter();
  // Vue d'ensemble se recharge (titres, courbe), puis l'onglet ouvert.
  refresh().catch((err) => showMessage(err.message, true));
}

// Onglets qui suivent le filtre : le bouton « Lignes » n'apparaît que sur eux.
const FILTERED_PAGES = new Set(["apercu", "performance", "visualisations", "projection"]);
let filterUseful = false; // au moins deux lignes ou deux comptes à choisir

function renderLineFilter() {
  const groups = cleanFilter();
  const total = groups.reduce((n, g) => n + g.lines.length, 0);
  filterUseful = total >= 2 || groups.length >= 2;
  renderFilterButton();
  const chip = (text, active, onClick, title) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = `chip${active ? " active" : " off"}`;
    b.textContent = text;
    b.title = title;
    b.setAttribute("aria-pressed", String(active));
    b.addEventListener("click", onClick);
    return b;
  };
  const kept = (g) => !lineFilter.accounts.includes(g.account.id);
  // Il reste toujours au moins une ligne ou un compte compté.
  const wouldEmpty = (accounts, lines) => !groups.some((g) => !accounts.includes(g.account.id) && g.lines.some((l) => !lines.includes(l.key)));
  const apply = (accounts, lines) => {
    if (wouldEmpty(accounts, lines)) showMessage("Garde au moins une ligne.", true);
    else setFilter({ accounts, lines });
  };
  const rows = groups.map((g) => {
    const row = document.createElement("section");
    row.className = `filter-row${kept(g) ? "" : " removed"}`;
    const accountOn = kept(g);
    const own = new Set(g.lines.map((l) => l.key));
    // En-tête : le nom du compte, et à droite de quoi le retirer ou le remettre en entier.
    const head = document.createElement("div");
    head.className = "filter-row-head";
    const name = document.createElement("h3");
    name.append(accountBadge(g.account.name), g.account.name);
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "link-plain";
    toggle.textContent = accountOn ? "Retirer le compte" : "Remettre le compte";
    toggle.title = accountOn ? "Retirer tout ce compte (lignes et espèces)" : "Remettre tout ce compte";
    toggle.addEventListener("click", () => {
      if (accountOn) apply([...lineFilter.accounts, g.account.id], lineFilter.lines.filter((k) => !own.has(k)));
      else apply(lineFilter.accounts.filter((id) => id !== g.account.id), lineFilter.lines.filter((k) => !own.has(k)));
    });
    head.append(name, toggle);
    const chips = document.createElement("div");
    chips.className = "filter-chips";
    row.append(head, chips);
    for (const l of g.lines) {
      const on = accountOn && !lineFilter.lines.includes(l.key);
      chips.append(chip(l.asset.name, on, () => {
        if (!accountOn) {
          // Compte retiré : on le remet avec cette seule ligne.
          const others = g.lines.filter((x) => x.key !== l.key).map((x) => x.key);
          apply(lineFilter.accounts.filter((id) => id !== g.account.id), [...lineFilter.lines.filter((k) => !own.has(k)), ...others]);
        } else if (on) apply(lineFilter.accounts, [...lineFilter.lines, l.key]);
        else apply(lineFilter.accounts, lineFilter.lines.filter((k) => k !== l.key));
      }, on ? `Retirer ${l.asset.name} de ${g.account.name}` : `Remettre ${l.asset.name} de ${g.account.name}`));
    }
    return row;
  });
  // « Tout compter » dans l'en-tête du panneau, visible seulement quand un filtre agit.
  const reset = $("filter-reset");
  reset.hidden = !filterActive();
  reset.onclick = () => setFilter({ accounts: [], lines: [] });
  $("line-filter").replaceChildren(...rows);
}

// Bouton « Filtres » de la barre du haut : remplace le bandeau de chaque onglet (D-094). En
// accent quand des lignes sont retirées, le détail dans son infobulle native.
function renderFilterButton() {
  const button = $("filter-toggle");
  button.hidden = !filterUseful || !FILTERED_PAGES.has(currentPage);
  button.classList.toggle("active", filterActive());
  // Icône seule : le détail est dans l'infobulle, l'icône en accent montre que le filtre agit.
  button.title = filterActive() ? `Calcul sans : ${filterSummary()}` : "Filtres";
}

function changePerf(update) {
  Object.assign(perf, update);
  savePerf();
  refreshPerformance().catch((err) => showMessage(err.message, true));
}

for (const b of document.querySelectorAll("[data-period]")) {
  b.addEventListener("click", () => changePerf({ period: b.dataset.period }));
}
for (const b of document.querySelectorAll("[data-preset]")) {
  b.addEventListener("click", () => changePerf({ preset: b.dataset.preset, start: null, end: null }));
}
for (const th of document.querySelectorAll("#perf-table th[data-sort]")) {
  th.querySelector("button").addEventListener("click", () => {
    const key = th.dataset.sort;
    // Nouvelle colonne : les montants du plus grand au plus petit, les périodes de la plus ancienne.
    const first = key === "period" ? "asc" : "desc";
    const same = perf.sort.key === key;
    perf.sort = { key, dir: same ? (perf.sort.dir === "asc" ? "desc" : "asc") : first };
    savePerf();
    if (lastPerformance) renderPerfTable(lastPerformance.periods);
  });
}
for (const b of document.querySelectorAll("[data-perf-chart]")) {
  b.addEventListener("click", () => {
    perf.chart = b.dataset.perfChart;
    savePerf();
    // Autre type de graphique : on repart d'un graphique neuf plutôt que de le transformer.
    charts["chart-performance"]?.destroy();
    delete charts["chart-performance"];
    if (lastPerformance) renderPerformance(lastPerformance);
  });
}
watchDates($("perf-start"), $("perf-end"), () => lastPerformance, (dates) => changePerf({ preset: null, ...dates }));
syncPerfControls(null);

// --- Alerte de variation du jour ------------------------------------------------------
// Tout se passe dans le navigateur : seuil gardé avec le profil, notification affichée par le
// système (aucun service tiers). Le centre de notifications de Windows ou de macOS garde son
// texte : il ne contient ni nom de ligne ni chiffre (D-167), le détail reste dans le bandeau.

const ALERT_KEY = "alerte";
const ALERT_SEEN_KEY = "alerte.vue";
const alertPref = loadPref(ALERT_KEY, { threshold: "2", notify: false });

function alertThreshold(value) {
  const number = Number(cleanDecimal(value ?? ""));
  return number > 0 ? number : null; // vide, 0 ou invalide : alerte coupée
}
// Réglage d'avant le seuil des cryptos (D-198) : une alerte coupée le reste, un seuil plus haut aussi.
if (alertPref.crypto === undefined) {
  const before = alertThreshold(alertPref.threshold);
  alertPref.crypto = before === null ? "" : before > 8 ? alertPref.threshold : "8";
}

// Variations du jour (total et actifs) dont la valeur absolue atteint leur seuil : celui des
// cryptos pour elles, et pour le total s'il n'y a qu'elles. Un actif détenu sur plusieurs comptes
// a la même variation partout : il n'est cité qu'une fois.
function alertItems(portfolio) {
  const limits = { bourse: alertThreshold(alertPref.threshold), crypto: alertThreshold(alertPref.crypto) };
  const crypto = new Set(lists.assets.filter((a) => a.asset_class === "crypto").map((a) => a.id));
  const onlyCrypto = portfolio.positions.length > 0 && portfolio.positions.every((p) => crypto.has(p.asset_id));
  const items = [];
  for (const [cur, t] of Object.entries(portfolio.totals)) {
    if (t.day_change_pct) items.push({ key: `total-${cur}`, label: "Total", pct: t.day_change_pct, limit: onlyCrypto ? limits.crypto : limits.bourse });
  }
  const seen = new Set();
  for (const p of portfolio.positions) {
    if (!p.day_change_pct || seen.has(p.asset_id)) continue;
    seen.add(p.asset_id);
    items.push({ key: `actif-${p.asset_id}`, label: p.asset, pct: p.day_change_pct, limit: crypto.has(p.asset_id) ? limits.crypto : limits.bourse });
  }
  // Number() ne sert qu'à comparer au seuil : aucun montant n'est recalculé ici.
  return items.filter((i) => i.limit !== null && Math.abs(Number(i.pct)) >= i.limit);
}

// Alerte fermée avec ✕ : lignes concernées retenues pour la journée. Elle revient le
// lendemain, ou plus tôt si une autre ligne franchit le seuil.
const ALERT_CLOSED_KEY = "alerte.fermee";
let alertKeys = [];
// Sans clic, l'alerte se referme seule après 20 s passées page visible (D-195). Elle ne revient
// pas à chaque actualisation, mais le lendemain, à la prochaine ouverture ou pour une autre ligne.
const ALERT_DELAY = 20;
let alertSeen = { day: "", keys: [] };
let alertLeft = ALERT_DELAY;
setInterval(() => {
  const el = $("alert");
  if (el.hidden || document.hidden || el.matches(":hover, :focus-within") || --alertLeft > 0) return;
  const today = isoDate(new Date());
  alertSeen = { day: today, keys: [...new Set([...(alertSeen.day === today ? alertSeen.keys : []), ...alertKeys])] };
  hideToast(el);
}, 1000);

function checkAlerts(portfolio) {
  const items = alertItems(portfolio);
  const el = $("alert");
  const shown = alertKeys;
  alertKeys = items.map((i) => i.key);
  const closed = loadPref(ALERT_CLOSED_KEY, { day: "", keys: [] });
  const dismissed = closed.day === isoDate(new Date()) && alertKeys.every((k) => closed.keys.includes(k));
  const seen = alertSeen.day === isoDate(new Date()) && alertKeys.every((k) => alertSeen.keys.includes(k));
  const show = items.length > 0 && !dismissed && !seen;
  if (show && (el.hidden || alertKeys.some((k) => !shown.includes(k)))) alertLeft = ALERT_DELAY;
  if (show) el.classList.remove("fading");
  if (show || !el.classList.contains("fading")) el.hidden = !show;
  syncToasts();
  if (!items.length) return;
  const text = items.map((i) => `${i.label} ${formatPct(i.pct)}`).join(", ");
  el.querySelector("[data-text]").textContent = `Forte variation du jour : ${text}.`;
  notifyOnce(items);
}

$("alert").querySelector("[data-close-toast]").addEventListener("click", () => {
  savePref(ALERT_CLOSED_KEY, { day: isoDate(new Date()), keys: alertKeys });
  $("alert").hidden = true;
  syncToasts();
});

// Une notification par jour au plus pour chaque ligne, même si la page se recharge.
const NOTIFY_TEXT = "Une ligne a fortement varié aujourd'hui. Le détail est dans l'app.";

function notifyOnce(items) {
  if (!alertPref.notify || !("Notification" in window) || Notification.permission !== "granted") return;
  const today = new Date().toISOString().slice(0, 10);
  const seen = loadPref(ALERT_SEEN_KEY, { day: today, keys: [] });
  if (seen.day !== today) Object.assign(seen, { day: today, keys: [] });
  if (items.every((i) => seen.keys.includes(i.key))) return;
  new Notification("Patrimoine", { body: NOTIFY_TEXT, tag: "patrimoine-variation" });
  seen.keys = [...new Set([...seen.keys, ...items.map((i) => i.key)])];
  savePref(ALERT_SEEN_KEY, seen);
}

const alertForm = $("form-alert");
alertForm.threshold.value = alertPref.threshold ?? "";
alertForm.crypto.value = alertPref.crypto;
alertForm.notify.checked = Boolean(alertPref.notify) && window.Notification?.permission === "granted";
alertForm.addEventListener("submit", (event) => event.preventDefault());
for (const name of ["threshold", "crypto"]) {
  alertForm.elements[name].addEventListener("change", () => {
    alertPref[name] = alertForm.elements[name].value.trim();
    savePref(ALERT_KEY, alertPref);
    if (lastPortfolio) checkAlerts(lastPortfolio);
  });
}
alertForm.notify.addEventListener("change", async () => {
  if (alertForm.notify.checked) {
    // L'autorisation se demande sur un clic de l'utilisateur, une seule fois par navigateur.
    const permission = window.Notification ? await Notification.requestPermission() : "denied";
    if (permission !== "granted") {
      alertForm.notify.checked = false;
      showMessage("Notifications refusées par le navigateur : seul le bandeau s'affichera.", true);
    }
  }
  alertPref.notify = alertForm.notify.checked;
  savePref(ALERT_KEY, alertPref);
  if (lastPortfolio) checkAlerts(lastPortfolio);
});
