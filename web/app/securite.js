// --- Carte Sécurité de Réglages (D-169) -------------------------------------------------------
// Trois parties : le chiffrement du profil ouvert (chiffrer, mot de passe, clé de secours, ne
// plus chiffrer), l'état du disque (FileVault lu sur Mac) avec le guide pour le chiffrer, et le
// ménage des anciennes copies en clair. Les formulaires et la fenêtre de la clé de secours
// viennent de web/profiles.js (`window.patrimoineProfils`) : la clé n'est gardée nulle part ici.
// La page ne fait que demander ; le serveur refait la liste à chaque demande (D-168) et ne
// touche que ce qu'elle contient. Rien n'est supprimé sans une confirmation à l'écran.

const SECURITY_KINDS = {
  "en-clair": "Copie en clair",
  "ancienne-cle": "Ancienne clé",
  corbeille: "Corbeille",
  "mise-de-cote": "Mise de côté",
  "ancien-dossier": "Ancien dossier",
};
const SECURITY_PLACES = {
  sauvegardes: "Sauvegardes",
  "autre-disque": "Dossier de copie",
  corbeille: "Corbeille",
  profils: "Profils",
  donnees: "Données",
  "ancien-dossier": "Ancien dossier",
};
const SECURITY_MACHINE_KINDS = ["corbeille", "ancien-dossier"]; // à l'ordinateur : code redemandé
let securityItems = [];
const securitySelected = new Set();
let securityProfile = null;

function securityTools() {
  return window.patrimoineProfils;
}

// Bouton occupé pendant une action longue (déchiffrement par scrypt, copie de la base).
async function securityBusy(form, work, errorEl) {
  const button = form.querySelector("button[type=submit]");
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  try {
    await work();
  } catch (err) {
    securityTools().showError(errorEl, err.message);
  } finally {
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
}

// --- Ce profil ---------------------------------------------------------------------------

function renderSecurityProfile(state) {
  const part = $("security-profile");
  const profile = state.enabled ? state.current : null;
  securityProfile = profile;
  part.hidden = false;
  $("security-profile-error").hidden = true;
  const pill = $("security-profile-state");
  const tools = $("security-profile-actions");
  tools.replaceChildren();
  document.querySelectorAll("#security-profile .profile-inline").forEach((el) => el.remove());
  if (!profile) {
    pill.hidden = true;
    const row = pill.parentElement;
    row.replaceChildren(pill, Object.assign(document.createElement("span"), {
      className: "muted small", id: "security-profile-hint",
      textContent: "Crée un profil (carte Profils) pour chiffrer tes données.",
    }), tools);
    return;
  }
  $("security-profile-hint")?.remove();
  if (profile.demo) {
    part.hidden = true; // profil Démo : données fictives, jamais chiffré
    return;
  }
  pill.hidden = false;
  pill.className = `pill ${profile.encrypted ? "ok" : "warn"}`;
  pill.textContent = profile.encrypted ? "Chiffré" : "Non chiffré";
  const t = securityTools();
  const row = pill.parentElement;
  if (!profile.encrypted) {
    tools.append(t.linkButton("Chiffrer ce profil", "link edit", () => encryptForm(row, profile)));
  } else {
    tools.append(
      t.linkButton("Mot de passe", "link edit", () => passwordForm(row, profile)),
      t.linkButton("Clé de secours", "link edit", () => recoveryForm(row, profile)),
      t.linkButton("Ne plus chiffrer", "link", () => decryptForm(row, profile)),
    );
  }
}

function secretNote(text) {
  return Object.assign(document.createElement("p"), { className: "muted small", textContent: text });
}

function encryptForm(row, profile) {
  const t = securityTools();
  t.openInline(row, (form, error) => {
    let current = null;
    if (profile.has_code) {
      current = t.input("current", { type: "password", autocomplete: "current-password", required: true });
      form.append(t.field("Code actuel", current));
    }
    const password = t.input("password", { type: "password", autocomplete: "new-password", minLength: 12, required: true, placeholder: "12 caractères au moins" });
    const confirm = t.input("confirm", { type: "password", autocomplete: "new-password", minLength: 12, required: true });
    form.append(
      t.field("Mot de passe", password), t.field("Confirmer", confirm),
      secretNote("Une clé de secours à noter te sera donnée. Le fichier en clair est remplacé par sa copie chiffrée ; ses restes sur le disque ne sont couverts que par le chiffrement du disque."),
      t.actions("Chiffrer", "primary"),
    );
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      if (password.value !== confirm.value) {
        t.showError(error, "Les deux mots de passe sont différents.");
        confirm.select();
        return;
      }
      securityBusy(form, async () => {
        const res = await t.send(`/api/profiles/${encodeURIComponent(profile.id)}/encrypt`, { body: { password: password.value, current: current?.value ?? "" } });
        await t.showRecoveryKey(res.recovery_key, profile.name);
        t.reloadWith("Profil chiffré.");
      }, error);
    });
  });
}

function passwordForm(row, profile) {
  const t = securityTools();
  t.openInline(row, (form, error) => {
    const current = t.input("current", { type: "password", autocomplete: "current-password", required: true });
    const password = t.input("new", { type: "password", autocomplete: "new-password", minLength: 12, required: true, placeholder: "12 caractères au moins" });
    const confirm = t.input("confirm", { type: "password", autocomplete: "new-password", minLength: 12, required: true });
    form.append(
      t.field("Mot de passe actuel", current), t.field("Nouveau mot de passe", password), t.field("Confirmer", confirm),
      secretNote("Les données ne sont pas rechiffrées. L'ancien mot de passe reste valable dans les anciennes copies de la liste des profils : s'il a pu être vu, refais la clé de secours."),
      t.actions("Changer", "primary"),
    );
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      if (password.value !== confirm.value) {
        t.showError(error, "Les deux mots de passe sont différents.");
        confirm.select();
        return;
      }
      securityBusy(form, async () => {
        await t.send(`/api/profiles/${encodeURIComponent(profile.id)}/code`, { method: "PUT", body: { current: current.value, new: password.value } });
        t.reloadWith("Mot de passe changé.");
      }, error);
    });
  });
}

function recoveryForm(row, profile) {
  const t = securityTools();
  t.openInline(row, (form, error) => {
    const password = t.input("password", { type: "password", autocomplete: "current-password", required: true });
    form.append(
      t.field("Mot de passe", password),
      secretNote("La base est rechiffrée avec une nouvelle clé : l'ancienne clé de secours et les anciens mots de passe n'ouvrent plus la base actuelle. Les copies faites avant restent ouvrables par un ancien secret : range-les plus bas."),
      t.actions("Refaire la clé", "primary"),
    );
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      securityBusy(form, async () => {
        const res = await t.send(`/api/profiles/${encodeURIComponent(profile.id)}/recovery-key`, { body: { password: password.value } });
        await t.showRecoveryKey(res.recovery_key, profile.name);
        t.reloadWith("Nouvelle clé de secours enregistrée.");
      }, error);
    });
  });
}

function decryptForm(row, profile) {
  const t = securityTools();
  t.openInline(row, (form, error) => {
    const password = t.input("password", { type: "password", autocomplete: "current-password", required: true });
    const warning = Object.assign(document.createElement("p"), {
      className: "delete-warning small",
      textContent: "La base repasse en clair : n'importe qui ayant accès au fichier peut la lire. Le mot de passe reste le code du profil, sans plus.",
    });
    form.append(warning, t.field("Mot de passe", password), t.actions("Ne plus chiffrer", "danger"));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!(await askConfirm(`Ne plus chiffrer « ${profile.name} » ?`, { detail: "Ses données seront lisibles sans mot de passe dans le dossier des données.", ok: "Ne plus chiffrer" }))) return;
      securityBusy(form, async () => {
        await t.send(`/api/profiles/${encodeURIComponent(profile.id)}/decrypt`, { body: { password: password.value } });
        t.reloadWith("Profil déchiffré. Son mot de passe est devenu son code.");
      }, error);
    });
  });
}

// --- Disque ------------------------------------------------------------------------------

function renderSecurityDisk(data) {
  // Seulement le guide du système utilisé (D-192) ; système inconnu : tous.
  for (const guide of document.querySelectorAll("[data-disk-guide]")) {
    guide.hidden = data.guides.length > 0 && !data.guides.includes(guide.dataset.diskGuide);
  }
  const pill = $("security-disk-state");
  if (data.platform === "mac" && data.encrypted === true) {
    pill.className = "pill ok";
    pill.textContent = "FileVault actif";
  } else if (data.platform === "mac" && data.encrypted === false) {
    pill.className = "pill warn";
    pill.textContent = "FileVault inactif";
  } else if (data.platform === "mac") {
    pill.className = "pill";
    pill.textContent = "FileVault : état inconnu";
  } else {
    pill.className = "pill";
    pill.textContent = "Disque : état non lu par l'app";
    pill.title = ["windows", "wsl"].includes(data.platform)
      ? "Windows ne l'indique qu'à un administrateur : vérifie dans ses Paramètres."
      : "Vérifie-le dans les réglages de ton système.";
  }
}

// --- Anciennes copies --------------------------------------------------------------------

function frenchSize(bytes) {
  if (bytes >= 1048576) return `${(bytes / 1048576).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} Mo`;
  return `${Math.max(1, Math.round(bytes / 1024)).toLocaleString("fr-FR")} Ko`;
}

function securityCopyRow(item) {
  const tr = document.createElement("tr");
  const box = document.createElement("input");
  box.type = "checkbox";
  box.checked = securitySelected.has(item.id);
  box.setAttribute("aria-label", `Choisir ${item.kind_label}`);
  box.addEventListener("change", () => {
    if (box.checked) securitySelected.add(item.id);
    else securitySelected.delete(item.id);
    syncSecurityCopies();
  });
  const first = document.createElement("td");
  first.append(box);
  let label = item.kind_label;
  if (item.files > 1) label += ` · ${item.files} fichiers`;
  const copy = clipCell(label, "clip");
  copy.title = item.kept ? `${item.name} · ${item.kept} fichier${item.kept > 1 ? "s" : ""} gardé${item.kept > 1 ? "s" : ""}, sans copie identique` : item.name;
  tr.append(first, copy, cell(item.place_label), cell(item.day ? frenchDate(item.day) : ""), cell(frenchSize(item.size), "num"));
  return tr;
}

// Copies que l'app n'a pas pu regarder. Un ancien dossier de copie (disque perdu, effacé) peut
// être oublié ; le dossier actuel se change dans la carte Réglages.
function renderSecurityReminders(reminders) {
  $("security-reminders").replaceChildren(...reminders.map((r) => {
    const line = Object.assign(document.createElement("p"), { className: "filter-banner fill-result warn small", textContent: r.text });
    if (r.forget) {
      const button = Object.assign(document.createElement("button"), { type: "button", className: "link-plain", textContent: "Ne plus vérifier" });
      button.addEventListener("click", async () => {
        const sure = await askConfirm("Ne plus vérifier ce dossier ?", {
          detail: "L'app oublie seulement son emplacement : les copies qu'il contient ne sont pas effacées.",
          ok: "Ne plus vérifier", danger: false,
        });
        if (!sure) return;
        try {
          const res = await api(`/api/profiles/${encodeURIComponent(securityProfile.id)}/copies/forget`, {
            method: "POST", body: JSON.stringify({ id: r.id }),
          });
          renderSecurityReminders(res.reminders);
        } catch (err) {
          securityTools().showError($("security-copies-error"), err.message);
        }
      });
      line.append(" ", button);
    }
    return line;
  }));
}

function renderSecurityCopies(data) {
  securityItems = data.items.map((i) => ({ ...i, kind_label: SECURITY_KINDS[i.kind] ?? i.kind, place_label: SECURITY_PLACES[i.place] ?? i.place }));
  for (const id of [...securitySelected]) if (!securityItems.some((i) => i.id === id)) securitySelected.delete(id);
  renderSecurityReminders(data.reminders ?? []);
  // Un dossier non vérifié : ne pas dire qu'il n'y a rien à ranger.
  $("security-copies-empty").hidden = securityItems.length > 0 || (data.reminders ?? []).some((r) => r.id.startsWith("dossier-"));
  $("security-copies-list").hidden = !securityItems.length;
  fillSortable("security-copies-table", securityItems, securityCopyRow, "Aucune ancienne copie.");
  syncSecurityCopies();
}

// Boutons et champ du code selon la sélection : chaque action seulement si toutes les copies
// choisies la permettent ; le code du profil quand la corbeille ou l'ancien dossier en font partie.
function syncSecurityCopies() {
  const chosen = securityItems.filter((i) => securitySelected.has(i.id));
  const form = $("form-security-copies");
  for (const button of form.querySelectorAll("[data-copies-action]")) {
    button.disabled = !chosen.length || !chosen.every((i) => i.actions.includes(button.dataset.copiesAction));
    button.hidden = button.dataset.copiesAction === "rechiffrer" && !securityItems.some((i) => i.actions.includes("rechiffrer"));
  }
  const needsCode = Boolean(securityProfile?.has_code) && chosen.some((i) => SECURITY_MACHINE_KINDS.includes(i.kind));
  form.querySelector("[data-copies-code]").hidden = !needsCode;
  form.code.required = needsCode;
  $("security-copies-all").checked = Boolean(securityItems.length) && chosen.length === securityItems.length;
}

$("security-copies-all").addEventListener("change", (e) => {
  if (e.target.checked) for (const i of securityItems) securitySelected.add(i.id);
  else securitySelected.clear();
  fillSortable("security-copies-table", securityItems, securityCopyRow, "Aucune ancienne copie.");
  syncSecurityCopies();
});

$("form-security-copies").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  const action = e.submitter?.dataset.copiesAction;
  const chosen = securityItems.filter((i) => securitySelected.has(i.id));
  if (!action || !chosen.length || !securityProfile) return;
  const error = $("security-copies-error");
  securityTools().showError(error, "");
  const count = `${chosen.length} copie${chosen.length > 1 ? "s" : ""}`;
  const confirmed = action === "supprimer"
    ? await askConfirm(`Supprimer ${count} ?`, {
      detail: `Les fichiers sont effacés de l'ordinateur${chosen.some((i) => i.kind === "ancien-dossier") ? " (l'ancien dossier de données : seuls les fichiers dont la copie est prouvée dans le dossier actuel)" : ""}. Sur un SSD, l'effacement n'est pas garanti : le chiffrement du disque couvre ces restes.`,
    })
    : await askConfirm(`Rechiffrer ${count} ?`, {
      detail: "Chaque copie en clair est remplacée par la même copie, chiffrée avec la clé du profil et relue avant de prendre sa place.",
      ok: "Rechiffrer", danger: false,
    });
  if (!confirmed) return;
  const buttons = form.querySelectorAll("button");
  buttons.forEach((b) => (b.disabled = true));
  try {
    const res = await api(`/api/profiles/${encodeURIComponent(securityProfile.id)}/copies`, {
      method: "POST",
      body: JSON.stringify({ action, ids: chosen.map((i) => i.id), code: form.code.value }),
    });
    form.code.value = "";
    securitySelected.clear();
    renderSecurityCopies(res);
    if (res.done.length) showMessage(action === "supprimer" ? `${res.done.length} copie${res.done.length > 1 ? "s" : ""} supprimée${res.done.length > 1 ? "s" : ""}.` : `${res.done.length} copie${res.done.length > 1 ? "s" : ""} rechiffrée${res.done.length > 1 ? "s" : ""}.`);
    if (res.errors.length) securityTools().showError(error, `${res.errors.length} copie${res.errors.length > 1 ? "s" : ""} non rangée${res.errors.length > 1 ? "s" : ""} : ${res.errors[0].error}`);
  } catch (err) {
    securityTools().showError(error, err.message);
    form.code.select();
  } finally {
    syncSecurityCopies();
  }
});

bindSortable("security-copies-table", ["size"]);

async function refreshSecurity() {
  const [state, disk] = await Promise.all([api("/api/profiles"), api("/api/security")]);
  renderSecurityProfile(state);
  renderSecurityDisk(disk);
  const profile = state.enabled ? state.current : null;
  const part = $("security-copies");
  part.hidden = !profile || profile.demo;
  if (part.hidden) return;
  try {
    renderSecurityCopies(await api(`/api/profiles/${encodeURIComponent(profile.id)}/copies`));
  } catch (err) {
    part.hidden = true; // refusé (profil non ouvert) : le reste de la carte reste utile
  }
}
