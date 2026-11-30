// Touche Entrée dans un champ de saisie (D-150) : elle valide ce qui vient d'être écrit et passe
// au champ suivant du formulaire ; sur le dernier champ, elle envoie le formulaire (comme
// « Enregistrer »). Hors formulaire (seuil d'alerte, dates de la Performance, recherche), elle
// valide en quittant le champ. Les zones de texte sur plusieurs lignes gardent leur retour à
// la ligne. Chargé avant profiles.js : l'écran de choix du profil en profite aussi. Aucun
// accès réseau, aucune donnée lue.
(() => {
  // Champs où l'on écrit une ligne (les cases, boutons, fichiers et curseurs gardent Entrée).
  const WRITABLE = new Set(["text", "search", "number", "password", "email", "tel", "url", "date", "month", "time", "datetime-local"]);

  const isField = (el) => {
    if (!(el instanceof HTMLElement) || el.disabled || el.readOnly || el.hidden) return false;
    if (el.getClientRects().length === 0) return false; // masqué (hidden, display: none)
    if (el instanceof HTMLTextAreaElement || el instanceof HTMLSelectElement) return true;
    return el instanceof HTMLInputElement && (WRITABLE.has(el.type) || el.type === "checkbox");
  };

  document.addEventListener("keydown", (e) => {
    const input = e.target;
    if (e.key !== "Enter" || e.isComposing || e.defaultPrevented) return;
    if (e.shiftKey || e.ctrlKey || e.altKey || e.metaKey) return;
    if (!(input instanceof HTMLInputElement) || !WRITABLE.has(input.type)) return;
    if (input.dataset.enter === "native") return;
    const form = input.form;
    if (!form) {
      e.preventDefault();
      input.blur();
      return;
    }
    e.preventDefault();
    const fields = [...form.elements].filter((el) => el === input || isField(el));
    const next = fields[fields.indexOf(input) + 1];
    if (next) {
      next.focus();
      if (next instanceof HTMLInputElement && next.type !== "checkbox") next.select?.(); // select() absent des champs date
    } else {
      input.blur();
      form.requestSubmit();
    }
  });

  // Œil des champs de code (D-154) : un bouton à nous, le même sur Windows, Mac et Linux, à la
  // place de l'œil que WebView2 (Edge) dessine seul dans un champ de mot de passe et après
  // lequel on ne pouvait plus écrire. Un clic montre ou cache ce qui est tapé, sans quitter le
  // champ ni déplacer le curseur. Posé sur chaque champ de type « password », y compris ceux
  // que la page crée plus tard (formulaires de la carte Profils, tutoriel).
  const SVG = "http://www.w3.org/2000/svg";

  function setShown(input, button, shown) {
    input.type = shown ? "text" : "password";
    button.setAttribute("aria-pressed", String(shown));
    button.setAttribute("aria-label", shown ? "Cacher le code" : "Afficher le code");
    button.title = button.getAttribute("aria-label");
    button.querySelector("use").setAttribute("href", shown ? "#i-eye-off" : "#i-eye");
  }

  function addReveal(input) {
    if (input.dataset.reveal) return;
    input.dataset.reveal = "1";
    const box = document.createElement("span");
    box.className = "reveal";
    const button = document.createElement("button");
    button.type = "button";
    button.className = "reveal-toggle";
    const icon = document.createElementNS(SVG, "svg");
    icon.setAttribute("class", "ic");
    icon.setAttribute("aria-hidden", "true");
    icon.append(document.createElementNS(SVG, "use"));
    button.append(icon);
    input.replaceWith(box);
    box.append(input, button);
    setShown(input, button, false);
    // Le champ garde la main : le bouton ne prend pas le focus au clic.
    button.addEventListener("pointerdown", (e) => e.preventDefault());
    button.addEventListener("click", () => {
      const { selectionStart: start, selectionEnd: end } = input;
      setShown(input, button, input.type === "password");
      input.focus();
      if (start !== null) input.setSelectionRange(start, end);
    });
    // Formulaire vidé ou envoyé : le code redevient caché.
    const hide = () => setShown(input, button, false);
    input.form?.addEventListener("reset", hide);
    input.form?.addEventListener("submit", hide);
  }

  const scan = (root) => {
    if (root instanceof HTMLInputElement && root.type === "password") addReveal(root);
    else root.querySelectorAll?.('input[type="password"]').forEach(addReveal);
  };
  scan(document);
  new MutationObserver((changes) => {
    for (const change of changes) change.addedNodes.forEach(scan);
  }).observe(document.documentElement, { childList: true, subtree: true });
})();
