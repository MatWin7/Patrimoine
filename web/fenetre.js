// Actions « Fenêtre » de la carte Aide de Réglages (D-127) : les actions de l'ancienne barre de menu de
// la fenêtre (blanche en thème sombre). Seulement dans la fenêtre de l'app, ouverte avec
// « ?fenetre » ; le serveur confirme qu'une fenêtre est bien ouverte. Chaque action est une
// route fixe de l'API locale (aucun pont Python exposé à la page, aucun paramètre envoyé).
// Indépendant de app.js : il reste utilisable sur l'écran de choix du profil ou si app.js plante.
// « Choisir un dossier » (D-199) : la boîte du système remplit le champ, rien n'est enregistré.
(() => {
  if (!new URLSearchParams(location.search).has("fenetre")) return;
  const $ = (id) => document.getElementById(id);
  const panel = $("window-actions");
  const error = $("window-error");
  const ROUTES = { browser: "/api/window/browser", folder: "/api/window/folder", zoom: "/api/window/zoom" };
  const FAILED = {
    browser: "Le navigateur n'a pas pu être ouvert.",
    folder: "Le dossier des données n'a pas pu être ouvert.",
    zoom: "Le zoom n'a pas pu être remis à 100 %.",
  };

  function showError(text) {
    error.textContent = text;
    error.hidden = !text;
  }

  async function run(action) {
    if (action === "reload") {
      location.reload();
      return;
    }
    showError("");
    try {
      const res = await fetch(ROUTES[action], { method: "POST" });
      const data = res.ok ? await res.json() : {};
      if (!data.done) throw new Error();
    } catch {
      showError(FAILED[action]);
    }
  }

  const opened = fetch("/api/window").then((res) => (res.ok ? res.json() : {})).catch(() => ({}));

  async function folderButton(input, place) {
    if (!(await opened).window) return;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary";
    button.textContent = "Choisir un dossier";
    button.addEventListener("click", async () => {
      if (input.disabled) return; // réglage fixé par .env
      button.disabled = true;
      try {
        const res = await fetch("/api/window/choose-folder", { method: "POST" });
        const { folder } = res.ok ? await res.json() : {};
        if (folder) input.value = folder;
      } catch {
        // serveur injoignable : le chemin s'écrit encore à la main
      } finally {
        button.disabled = false;
        input.focus();
      }
    });
    place(button);
  }
  window.patrimoineFenetre = { folderButton };

  opened
    .then((info) => {
      if (!info.window) return;
      panel.querySelector('[data-window="zoom"]').hidden = !info.zoom;
      panel.hidden = false;
      panel.querySelectorAll("[data-window]").forEach((button) => {
        button.addEventListener("click", () => run(button.dataset.window));
      });
    }); // serveur injoignable : pas d'actions, la page le signale déjà
})();
