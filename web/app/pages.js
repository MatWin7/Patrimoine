// --- Pages (onglets) ---------------------------------------------------------------
// Une seule page visible à la fois ; l'adresse (#performance...) garde la page au
// rechargement et permet le bouton « Précédent » du navigateur.

const PAGES = {
  visualisations: refreshVisualisations, performance: refreshBenchmark, // la comparaison vit dans Performance (D-133)
  projection: () => Promise.all([refreshProjection(), refreshTargets()]),
  sante: () => refreshDataHealth(),
  reglages: () => refreshSecurity().catch((err) => showMessage(err.message, true)),
  revenus: () => refreshIncome(), fiscalite: () => refreshTax(), crypto: () => refreshAave().finally(refreshRewards).finally(refreshBorrows),
};
// Anciennes adresses (favoris) : Calendrier, Allocation cible et Comparaison ont rejoint d'autres pages.
const PAGE_ALIASES = { calendrier: "visualisations", cible: "projection", comparaison: "performance" };
// Page sans onglet à elle : l'autre vue de « Gérer » (D-198).
const PAGE_TABS = { comptes: "gerer" };
// Nom affiché d'un onglet (sans son icône ni sa pastille) ; la roue dentée n'a que son libellé.
const tabName = (a) => a.querySelector(".tab-label")?.textContent ?? a.getAttribute("aria-label") ?? "";
let currentPage = "apercu";

function showPage() {
  stopArranging(); // avant de lire le nom de l'onglet (les cases du réglage en font partie)
  const asked = location.hash.slice(1);
  if (PAGE_ALIASES[asked]) {
    history.replaceState(null, "", `#${PAGE_ALIASES[asked]}`);
    return showPage();
  }
  // Sans adresse : le premier onglet affiché, dans l'ordre choisi.
  const name = asked || $("tabs").querySelector("[data-tab]:not([hidden])").dataset.tab;
  currentPage = document.querySelector(`[data-page="${name}"]`) ? name : "apercu";
  for (const page of document.querySelectorAll("[data-page]")) page.hidden = page.dataset.page !== currentPage;
  for (const tab of document.querySelectorAll("[data-tab]")) {
    const open = tab.dataset.tab === (PAGE_TABS[currentPage] ?? currentPage);
    tab.classList.toggle("active", open);
    tab.setAttribute("aria-current", open ? "page" : "false");
  }
  const tab = document.querySelector(`[data-tab="${PAGE_TABS[currentPage] ?? currentPage}"]`);
  $("current-page").textContent = tab ? tabName(tab) : "";
  // Fenêtre étroite : la barre d'onglets défile (D-115), l'onglet ouvert reste visible.
  const bar = $("tabs");
  if (tab && bar.scrollWidth > bar.clientWidth) bar.scrollLeft = tab.offsetLeft - bar.offsetLeft - (bar.clientWidth - tab.offsetWidth) / 2;
  closeMenu();
  renderFilterButton();
  resizeCharts();
  if (!loadedPages.has(currentPage)) document.querySelector(`[data-page="${currentPage}"]`).dataset.loading = "";
  loadPage();
}

// Premier chargement d'une page (D-199) : des blocs gris à la place des chiffres et des graphiques
// pas encore arrivés (`data-loading`, styles.css), retirés dès la réponse, même en échec.
const loadedPages = new Set();
const WITH_REFRESH = ["apercu", "performance", "positions"]; // remplies par refresh(), pas par PAGES
function pagesLoaded(names) {
  for (const name of names) {
    loadedPages.add(name);
    delete document.querySelector(`[data-page="${name}"]`).dataset.loading;
  }
}

// Un graphique dessiné dans une page cachée (ou une carte repliée) a une taille nulle : on le recalcule.
function resizeCharts() {
  for (const canvas of document.querySelectorAll(`[data-page="${currentPage}"] canvas`)) charts[canvas.id]?.resize();
}

// --- Disposition des cartes (D-070) ------------------------------------------------------
// Chaque page range ses cartes (data-card) dans l'ordre choisi, gardé avec le profil comme
// les autres réglages d'affichage. Les éléments fixes (Total, filtre, bandeaux) restent en haut.
// Mode « Réorganiser » : cartes repliées sur leur titre, déplaçables à la souris, au doigt ou
// au clavier ; hors de ce mode, rien ne bouge par accident.
const LAYOUT_KEY = "disposition";
const layout = loadPref(LAYOUT_KEY, {});
// Gérer s'est coupé en deux pages (D-198) : l'ordre choisi avant suit ses cartes.
const ACCOUNT_CARDS = ["comptes", "actifs", "divisions"];
if (!layout.comptes && layout.gerer?.some((c) => ACCOUNT_CARDS.includes(c))) {
  layout.comptes = layout.gerer.filter((c) => ACCOUNT_CARDS.includes(c));
  layout.gerer = layout.gerer.filter((c) => !ACCOUNT_CARDS.includes(c));
}
const defaultLayout = {};
const pageCards = (page) => [...page.children].filter((el) => el.matches(".card[data-card]"));
const shownCards = (page) => pageCards(page).filter((card) => !card.hidden);

function applyLayout(page) {
  const name = page.dataset.page;
  const saved = layout[name] ?? defaultLayout[name];
  const cards = pageCards(page);
  const rank = (card) => {
    const i = saved.indexOf(card.dataset.card);
    return i < 0 ? saved.length + defaultLayout[name].indexOf(card.dataset.card) : i; // carte nouvelle : à la fin
  };
  // Une ligne qui ferme la page (Fiscalité) reste sous les cartes.
  const bar = page.querySelector(":scope > [data-after-cards]") ?? page.querySelector(":scope > .layout-bar");
  for (const card of cards.sort((a, b) => rank(a) - rank(b))) page.insertBefore(card, bar);
}

function stopArranging() {
  for (const page of document.querySelectorAll(".page.arranging")) {
    page.classList.remove("arranging");
    for (const card of pageCards(page)) {
      card.removeAttribute("tabindex");
      card.removeAttribute("aria-label");
    }
    page.querySelector(".layout-bar").replaceChildren(arrangeButton(page));
  }
  stopArrangingTabs();
  resizeCharts();
}

// « Réorganiser » : les cartes de la page (s'il y en a au moins deux) et la barre d'onglets.
function arrangeButton(page) {
  const button = smallButton("Réorganiser", "Changer l'ordre des cartes de cette page et des onglets, masquer un onglet", () => {
    stopArranging();
    page.classList.add("arranging");
    const movable = shownCards(page).length >= 2;
    for (const card of movable ? shownCards(page) : []) {
      card.tabIndex = 0;
      card.setAttribute("aria-label", `Carte « ${card.querySelector("h2").textContent} » : flèches pour la déplacer`);
    }
    startArrangingTabs();
    const help = document.createElement("span");
    help.className = "muted small";
    help.textContent = movable
      ? "Glisse les cartes et les onglets à la souris ou au doigt (au clavier : Tab puis flèches) ; décoche un onglet pour le masquer."
      : "Glisse les onglets à la souris ou au doigt (au clavier : Tab puis flèches) ; décoche un onglet pour le masquer.";
    const buttons = [help];
    if (movable) {
      buttons.push(smallButton("Cartes par défaut", "Revenir à l'ordre d'origine des cartes de cette page", () => {
        delete layout[page.dataset.page];
        savePref(LAYOUT_KEY, layout);
        applyLayout(page);
      }, "secondary"));
    }
    buttons.push(
      smallButton("Onglets par défaut", "Tous les onglets affichés, dans l'ordre d'origine", () => {
        Object.assign(tabsOrder, { order: null, hidden: [] });
        savePref(TABS_KEY, tabsOrder);
        applyTabsOrder();
      }, "secondary"),
      smallButton("Terminé", "Quitter le mode Réorganiser", stopArranging, "primary"),
    );
    page.querySelector(".layout-bar").replaceChildren(...buttons);
    (movable ? shownCards(page)[0] : movableTabs()[0]).focus();
  });
  return button;
}

// Toutes les pages ont le bouton : même une page d'une seule carte permet de régler les onglets.
for (const page of document.querySelectorAll(".page[data-page]")) {
  defaultLayout[page.dataset.page] = pageCards(page).map((c) => c.dataset.card);
  const bar = document.createElement("div");
  bar.className = "layout-bar";
  bar.append(arrangeButton(page));
  page.append(bar);
  if (pageCards(page).length < 2) continue; // une seule carte : rien à réordonner
  applyLayout(page);
  makeReorderable(page, ".card[data-card]", ".page.arranging > .card[data-card]", (cards) => {
    layout[page.dataset.page] = cards.map((c) => c.dataset.card);
    savePref(LAYOUT_KEY, layout);
  });
}

// --- Ordre et masquage des onglets (D-072, D-073) --------------------------------------------
// Réglés dans le mode « Réorganiser », gardés avec le profil comme la disposition des
// cartes ; « Gérer » reste en dernier et toujours affiché. Pendant le réglage, les onglets
// masqués réapparaissent grisés, avec une case pour les afficher de nouveau.
const TABS_KEY = "onglets";
const tabsOrder = loadPref(TABS_KEY, { order: null, hidden: [] });
if (!Array.isArray(tabsOrder.hidden)) tabsOrder.hidden = [];
const movableTabs = () => [...$("tabs").querySelectorAll("[data-tab]")].filter((a) => a.dataset.tab !== "gerer");
let cryptoTabUseful = true; // sans crypto, l'onglet n'a rien à montrer (D-198)
const defaultTabs = movableTabs().map((a) => a.dataset.tab);

function applyTabsOrder() {
  const saved = Array.isArray(tabsOrder.order) ? tabsOrder.order : defaultTabs;
  const rank = (a) => {
    const i = saved.indexOf(a.dataset.tab);
    return i < 0 ? saved.length + defaultTabs.indexOf(a.dataset.tab) : i; // onglet nouveau : à la fin
  };
  const gerer = $("tabs").querySelector('[data-tab="gerer"]');
  const arranging = $("tabs").classList.contains("arranging");
  for (const a of movableTabs().sort((x, y) => rank(x) - rank(y))) {
    $("tabs").insertBefore(a, gerer);
    const masked = tabsOrder.hidden.includes(a.dataset.tab);
    a.hidden = (masked && !arranging) || (a.dataset.tab === "crypto" && !cryptoTabUseful);
    a.classList.toggle("masked", masked);
    const box = a.querySelector(".tab-shown");
    if (box) box.checked = !masked;
  }
}

function startArrangingTabs() {
  const tabs = $("tabs");
  tabs.classList.add("arranging", "open"); // petit écran : le menu s'ouvre pour montrer les onglets
  for (const a of movableTabs()) {
    const name = tabName(a);
    const box = document.createElement("input");
    box.type = "checkbox";
    box.className = "tab-shown";
    box.setAttribute("aria-label", `Afficher l'onglet « ${name} »`);
    box.addEventListener("change", () => {
      const others = tabsOrder.hidden.filter((t) => t !== a.dataset.tab);
      tabsOrder.hidden = box.checked ? others : [...others, a.dataset.tab];
      savePref(TABS_KEY, tabsOrder);
      applyTabsOrder();
    });
    a.prepend(box);
    a.setAttribute("aria-label", `Onglet « ${name} » : flèches pour le déplacer`);
  }
  applyTabsOrder();
}

function stopArrangingTabs() {
  const tabs = $("tabs");
  if (!tabs.classList.contains("arranging")) return;
  tabs.classList.remove("arranging", "open");
  for (const box of tabs.querySelectorAll(".tab-shown")) box.remove();
  for (const a of movableTabs()) a.removeAttribute("aria-label");
  applyTabsOrder();
}

// Pendant le réglage, un clic sur un onglet ne change pas de page (la case, elle, reste cochable).
$("tabs").addEventListener("click", (e) => {
  if ($("tabs").classList.contains("arranging") && !e.target.matches(".tab-shown")) e.preventDefault();
}, true);
makeReorderable($("tabs"), 'a[data-tab]:not([data-tab="gerer"])', '#tabs.arranging a[data-tab]', (tabs, moved) => {
  tabsOrder.order = tabs.map((a) => a.dataset.tab);
  savePref(TABS_KEY, tabsOrder);
  moved.focus();
});
applyTabsOrder();

function loadPage() {
  const name = currentPage;
  const loading = PAGES[name]?.().catch((err) => showMessage(err.message, true));
  if (!WITH_REFRESH.includes(name)) Promise.resolve(loading).then(() => pagesLoaded([name]));
}

window.addEventListener("hashchange", showPage);

// Change de page, puis agit une fois la page affichée (« hashchange » arrive après showPage).
function goToPage(name, then) {
  if (currentPage === name) return then();
  window.addEventListener("hashchange", then, { once: true });
  location.hash = `#${name}`;
}

// Menu « hamburger » des petits écrans : le même bloc d'onglets, affiché en liste à la demande.
function closeMenu() {
  $("tabs").classList.remove("open");
  $("menu-toggle").setAttribute("aria-expanded", "false");
}
$("menu-toggle").addEventListener("click", () => {
  const open = $("tabs").classList.toggle("open");
  $("menu-toggle").setAttribute("aria-expanded", String(open));
});
$("tabs").addEventListener("click", (e) => {
  // Même page re-cliquée : pas de hashchange. Pendant « Réorganiser », le menu reste ouvert.
  if (e.target.closest("a") && !$("tabs").classList.contains("arranging")) closeMenu();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeMenu();
});

let ttlMinutes = 5;

// Ce que montre Vue d'ensemble : le filtre de lignes (D-069) et le périmètre financier (D-143)
// demandent un second appel, servi par le cache des cours ; brut et net reprennent `portfolio`.
async function overviewView(portfolio) {
  for (;;) {
    const scope = totalScope.scope;
    const view = !filterActive() && scope !== "financier"
      ? { ...portfolio, scope }
      : await api(`/api/portfolio?${addExclude(new URLSearchParams())}`);
    if (scope === totalScope.scope) return view; // sinon, choix changé pendant l'attente : on relit
  }
}

// Changement de périmètre (D-197) : d'abord ce que montre l'onglet ouvert. Un calcul après l'autre :
// ensemble, ils se ralentissent sur le serveur et tout arrive en dernier.
let scopeRun = 0;
async function refreshScope() {
  const run = ++scopeRun;
  const openPage = () => (currentPage === "projection" ? refreshProjection() : PAGES[currentPage]?.());
  const steps = currentPage === "performance" ? [refreshPerformance, openPage, refreshHistory]
    : currentPage === "apercu" ? [refreshHistory, refreshPerformance]
      : [openPage, refreshHistory, refreshPerformance];
  if (lastPortfolio) steps.unshift(async () => renderPortfolio(lastPortfolio, await overviewView(lastPortfolio)));
  for (const step of steps) {
    if (run !== scopeRun) return; // un autre choix est arrivé entre-temps
    // Une carte en échec n'empêche pas les suivantes de suivre le nouveau périmètre.
    await Promise.resolve().then(step).catch((err) => showMessage(err.message, true));
  }
}

async function refresh(force = false) {
  // Prochaine actualisation automatique : le serveur ne rappelle les sources qu'une fois
  // le cache expiré, donc ce minuteur ne génère pas d'appels en trop.
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(
    () => refresh().catch((err) => showMessage(err.message, true)),
    ttlMinutes * 60 * 1000,
  );
  const [accounts, assets, operations] = await Promise.all([
    api("/api/accounts"),
    api("/api/assets"),
    api("/api/operations"),
  ]);
  renderLists(accounts, assets, operations);
  renderLineFilter();
  refreshDebts().catch((err) => showMessage(err.message, true)) // sans réseau : immédiat
    .then(refreshLogos).catch(() => {}); // initiales en attendant, ou si CoinGecko ne répond pas (D-173)
  refreshRecurring().catch((err) => showMessage(err.message, true)); // sans réseau : immédiat
  refreshSplits().catch((err) => showMessage(err.message, true)); // sans réseau (D-163)
  const portfolio = await api(force ? "/api/portfolio?force=true" : "/api/portfolio");
  ttlMinutes = portfolio.price_ttl_minutes;
  renderPortfolio(portfolio, await overviewView(portfolio));
  renderFilterButton();
  refreshDataHealth().catch(() => {}); // sans réseau ; après le portefeuille : les cours sont à jour (D-164)
  refreshDividends().catch((err) => showMessage(err.message, true)); // sans réseau : déjà connus
  // Après le portefeuille : la courbe finit au cours qui vient d'être mis en cache.
  refreshHistory()
    .catch((err) => {
      $("history-status").textContent = `Évolution indisponible : ${frenchError(err.message)}`;
    })
    .then(() => refreshDividends()) // arrivés avec l'historique des cours (D-171)
    .catch((err) => showMessage(err.message, true))
    .then(() => refreshPerformance()) // après l'historique : les clôtures sont déjà à jour
    .catch((err) => {
      $("perf-status").textContent = `Performance indisponible : ${frenchError(err.message)}`;
    })
    .then(() => pagesLoaded(WITH_REFRESH))
    .then(loadPage); // page ouverte (calendrier, comparaison...) mise à jour elle aussi
}

const orNull = (v) => (v && v.trim() !== "" ? v.trim() : null);
