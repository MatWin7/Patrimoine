// Profils (D-098) : plusieurs personnes sur le même ordinateur, une base chacune.
// Ce script tourne avant app.js : il demande au serveur quel profil est ouvert pour ce
// navigateur. Aucun ouvert : écran « Qui consulte ? ». Sinon (ou sans profils) : il range les
// réglages du navigateur sous ce profil puis charge app.js. Le jeton de session est un cookie
// HttpOnly que ce script ne lit jamais ; aucun montant ne passe par ici.
(() => {
  const $ = (id) => document.getElementById(id);
  const JSON_HEADERS = { "Content-Type": "application/json" };
  // Accès refusé (D-167) : l'app a été relancée depuis l'ouverture de la page, dont le cookie
  // ne vaut plus rien. Recharger affiche la page « Ouvre Patrimoine depuis son icône ».
  const accessLost = (res) => res.headers.get("X-Acces") === "required" && (location.reload(), true);

  // Requête vers l'API des profils ; annonce le profil affiché (X-Profile-Id), comme app.js.
  async function send(path, { method = "POST", body, raw, json = true, extra = {} } = {}) {
    const headers = { ...(raw ? { "Content-Type": "application/octet-stream" } : JSON_HEADERS), ...extra };
    if (window.patrimoineProfile) headers["X-Profile-Id"] = window.patrimoineProfile.id;
    let res;
    try {
      res = await fetch(path, { method, headers, body: raw ?? (body === undefined ? undefined : JSON.stringify(body)) });
    } catch {
      throw new Error(SERVER_DOWN);
    }
    if (res.ok) return res.status === 204 || !json ? res : res.json();
    if (accessLost(res)) throw new Error("Patrimoine a été relancé.");
    let detail = "Action impossible pour l'instant. Réessaie dans un moment.";
    try {
      const data = await res.json();
      if (typeof data.detail === "string") detail = frenchError(data.detail);
      else if (Array.isArray(data.detail)) detail = data.detail.map((e) => frenchError(e.msg)).join(" ; ");
    } catch {
      // réponse en texte (refus du serveur) : message générique
    }
    const error = new Error(detail);
    error.need = res.headers.get("X-Restore"); // restauration d'un fichier chiffré (D-168)
    throw error;
  }

  const call = (path, body) => send(path, { body: body ?? {} });

  function showError(el, text) {
    el.textContent = text ? frenchError(text) : "";
    el.hidden = !text;
  }

  // Pastille : initiale du nom sur la couleur du profil.
  function avatar(profile, el = document.createElement("span")) {
    el.className = "avatar";
    el.style.backgroundColor = profile.color; // pas le raccourci « background » : il réinitialise la taille (cover)
    el.style.backgroundImage = "";
    if (profile.photo) {
      // Photo choisie : elle remplace la lettre, qui n'est plus écrite du tout (data URL
      // gardée dans profils.json).
      el.textContent = "";
      el.classList.add("photo");
      el.style.backgroundImage = `url("${profile.photo}")`;
    } else {
      el.textContent = profile.name.trim().charAt(0).toUpperCase();
    }
    el.setAttribute("aria-hidden", "true");
    return el;
  }

  // Cadenas d'un profil qui a un code : écran « Qui consulte ? », menu du profil, carte Profils
  // de Réglages (D-154). Placé par la feuille de style selon l'endroit.
  function lockIcon(profile) {
    const text = profile?.encrypted ? "Chiffré, protégé par un mot de passe" : "Protégé par un code";
    const lock = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    lock.setAttribute("class", "ic picker-lock");
    lock.setAttribute("role", "img");
    lock.setAttribute("aria-label", text);
    const title = document.createElementNS("http://www.w3.org/2000/svg", "title");
    title.textContent = text;
    const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
    use.setAttribute("href", "#i-lock");
    lock.append(title, use);
    return lock;
  }

  // Fenêtre `data-hold` (tutoriel, clé de secours) : Échap ne la ferme pas (D-192). Bloquer « cancel »
  // ne suffit pas, le navigateur ferme quand même au second appui. Une fenêtre ouverte par-dessus
  // garde son Échap.
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    const open = [...document.querySelectorAll("dialog[open]")];
    if (open.length && open.every((d) => "hold" in d.dataset)) e.preventDefault();
  });

  // Clé de secours (D-169) : montrée une seule fois, dans une fenêtre qu'on ne ferme pas sans
  // l'avoir notée (la touche Échap est sans effet) ; pour le vérifier, on retape l'un de ses huit
  // groupes. Rendue une fois la clé notée : la page peut alors se recharger. La clé n'est gardée
  // nulle part par la page, et effacée de la fenêtre à sa fermeture.
  function showRecoveryKey(key, profileName) {
    return new Promise((resolve) => {
      const dlg = $("dlg-recovery");
      const form = $("form-recovery");
      const groups = key.split("-");
      const asked = Math.floor(Math.random() * groups.length);
      $("recovery-profile").textContent = profileName;
      // Numérotés par la feuille de style : la clé copiée ne contient que ses groupes.
      $("recovery-code").replaceChildren(...groups.map((g, i) => {
        const part = document.createElement("span");
        part.textContent = i < groups.length - 1 ? `${g}-` : g;
        return part;
      }));
      $("recovery-n").textContent = String(asked + 1);
      form.reset();
      showError($("recovery-error"), "");
      dlg.oncancel = (e) => e.preventDefault();
      $("recovery-print").onclick = () => window.print();
      form.onsubmit = (e) => {
        e.preventDefault();
        const typed = form.check.value.replace(/[\s-]/g, "").toUpperCase().replace(/0/g, "O").replace(/1/g, "I");
        if (typed !== groups[asked]) {
          showError($("recovery-error"), `Ce n'est pas le groupe n° ${asked + 1}. Vérifie la clé notée.`);
          form.check.select();
          return;
        }
        dlg.oncancel = null;
        dlg.close();
      };
      dlg.addEventListener("close", () => {
        $("recovery-code").textContent = "";
        form.reset();
        resolve();
      }, { once: true });
      dlg.showModal();
      form.check.focus();
    });
  }

  // Message vert après une action sur les profils (D-154) : la page se recharge juste après,
  // le texte attend donc dans la session de l'onglet et s'affiche une fois l'app chargée.
  const FLASH_KEY = "patrimoine.message";
  function reloadWith(text) {
    try {
      if (text) sessionStorage.setItem(FLASH_KEY, text);
    } catch {
      // stockage refusé (navigation privée) : pas de message, l'action est faite quand même
    }
    location.reload();
  }
  function takeFlash() {
    try {
      const text = sessionStorage.getItem(FLASH_KEY);
      sessionStorage.removeItem(FLASH_KEY);
      return text;
    } catch {
      return null;
    }
  }

  // La page de l'app, en plusieurs fichiers (D-139) : app.js (formats, API, tri, questions) puis
  // un fichier par partie de l'écran, dans web/app/. Ils partagent leurs fonctions comme un seul
  // script et s'exécutent dans cet ordre (`async = false`) : un fichier ne se sert, à son
  // chargement, que de ce que les précédents définissent. demarrage.js, le dernier, lance le
  // premier affichage une fois que tout est défini.
  const APP_FILES = [
    "app.js",
    "app/positions.js",
    "app/graphiques.js",
    "app/performance.js",
    "app/filtre.js",
    "app/comparaison.js",
    "app/visualisations.js",
    "app/exposition.js",
    "app/secteurs.js",
    "app/projection.js",
    "app/pages.js",
    "app/saisie.js",
    "app/verification.js",
    "app/reglages.js",
    "app/import.js",
    "app/programmes.js",
    "app/revenus.js",
    "app/dividendes.js",
    "app/fiche.js",
    "app/logos.js",
    "app/placement.js",
    "app/crypto.js",
    "app/cibles.js",
    "app/fiscalite.js",
    "app/dettes.js",
    "app/divisions.js",
    "app/visibilite.js",
    "app/sante.js",
    "app/securite.js",
    "app/demarrage.js",
  ];

  function loadApp() {
    const flash = takeFlash();
    for (const src of APP_FILES) {
      const script = document.createElement("script");
      script.src = src;
      script.async = false;
      document.body.append(script);
      // Après le dernier fichier, showMessage (app.js) existe : message vert laissé avant le
      // rechargement (profil enregistré, supprimé...).
      // Un message long contient un conseil : il reste affiché plus longtemps.
      if (flash && src === APP_FILES.at(-1)) script.onload = () => showMessage(flash, flash.length > 100 ? "info" : false);
    }
  }

  // Verrouillage (D-161) : par le bouton du menu du profil, ou après le délai sans geste
  // (web/inactivite.js). La page est masquée tout de suite, la session fermée sur le serveur,
  // puis la page revient sur « Qui consulte ? », qui dit pourquoi.
  const LOCK_KEY = "patrimoine.verrouillage";
  async function lockProfile(reason) {
    document.body.hidden = true; // fenêtres ouvertes comprises : plus aucun montant à l'écran
    try {
      if (reason) sessionStorage.setItem(LOCK_KEY, reason);
    } catch {
      // stockage refusé : l'écran de choix s'affiche sans la phrase
    }
    try {
      await send("/api/profiles/lock", { json: false });
    } catch {
      // serveur injoignable : il oubliera la session de lui-même après le même délai
    }
    location.reload();
  }
  function takeLockReason() {
    try {
      const text = sessionStorage.getItem(LOCK_KEY);
      sessionStorage.removeItem(LOCK_KEY);
      return text;
    } catch {
      return null;
    }
  }

  // --- Écran « Qui consulte ? » -----------------------------------------------------------

  function showPicker(state) {
    takeFlash(); // profil fermé ou supprimé : pas de message vert laissé pour plus tard
    const reason = takeLockReason();
    $("picker-locked").hidden = !reason;
    $("picker-locked").textContent = reason ?? "";
    document.querySelector("main").hidden = true;
    $("profile-picker").hidden = false;
    const form = $("picker-code");
    let chosen = null;

    async function open(profile, code = "") {
      try {
        await call(`/api/profiles/${encodeURIComponent(profile.id)}/open`, { code });
        location.reload();
      } catch (err) {
        showError($("picker-error"), err.message);
        form.code.select();
      }
    }

    $("picker-list").replaceChildren(...state.profiles.map((p) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "picker-profile";
      const name = document.createElement("span");
      name.textContent = p.name;
      button.append(avatar(p), name);
      if (p.has_code) {
        button.title = p.encrypted ? "Chiffré, protégé par un mot de passe" : "Protégé par un code";
        button.append(lockIcon(p));
      }
      button.addEventListener("click", () => {
        if (!p.has_code) return open(p);
        chosen = p;
        $("picker-name").textContent = p.name;
        $("picker-secret").textContent = p.encrypted ? "Mot de passe" : "Code";
        $("picker-forgot").hidden = !p.encrypted;
        $("picker-list").hidden = true;
        form.hidden = false;
        form.reset();
        showError($("picker-error"), "");
        form.code.focus();
      });
      return button;
    }));

    form.addEventListener("submit", (e) => {
      e.preventDefault();
      if (chosen) open(chosen, form.code.value);
    });
    $("picker-back").addEventListener("click", () => {
      form.hidden = true;
      $("picker-list").hidden = false;
    });
    // Mot de passe oublié (D-169) : la clé de secours rouvre le profil et en fixe un nouveau.
    const recover = $("picker-recover");
    $("picker-forgot").addEventListener("click", () => {
      $("picker-recover-name").textContent = chosen.name;
      form.hidden = true;
      recover.hidden = false;
      recover.reset();
      showError($("picker-recover-error"), "");
      recover.key.focus();
    });
    $("picker-recover-back").addEventListener("click", () => {
      recover.hidden = true;
      form.hidden = false;
      form.code.focus();
    });
    recover.addEventListener("submit", (e) => {
      e.preventDefault();
      recoverProfile(chosen, recover, $("picker-recover-error"));
    });
  }

  // Rouvre un profil chiffré avec sa clé de secours et un nouveau mot de passe : l'ancien ne sert
  // plus. Le profil garde sa clé de secours ; le mot de passe oublié reste dans les anciennes
  // copies de profils.json (nouvelle clé de secours dans Réglages > Sécurité pour les couper).
  async function recoverProfile(profile, form, errorEl) {
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
    try {
      await call(`/api/profiles/${encodeURIComponent(profile.id)}/open`, { recovery_key: form.key.value, new_code: form.password.value });
      reloadWith("Profil rouvert avec la clé de secours. Nouveau mot de passe enregistré.");
    } catch (err) {
      showError(errorEl, err.message);
      form.key.select();
    } finally {
      button.disabled = false;
      button.removeAttribute("aria-busy");
    }
  }

  // --- Profil ouvert : nom en haut de la page, code ---------------------------------------

  // Les autres profils, dans la fenêtre du bouton en haut à droite : un clic ouvre le profil
  // choisi (le serveur remplace la session), avec son code s'il en a un, sans repasser par
  // l'écran « Qui consulte ? ».
  function showOthers(profile, profiles) {
    const others = profiles.filter((p) => p.id !== profile.id);
    const box = $("profile-others");
    const form = $("form-profile-open");
    const recover = $("form-profile-recover");
    recover.hidden = true;
    box.hidden = !others.length;
    $("profile-others-title").hidden = !others.length;
    box.setAttribute("aria-labelledby", "profile-others-title");
    form.hidden = true;
    let chosen = null;
    async function open(target, code = "") {
      try {
        await call(`/api/profiles/${encodeURIComponent(target.id)}/open`, { code });
        location.reload();
      } catch (err) {
        showError($("profile-open-error"), err.message);
        form.hidden = false;
        form.code.select();
      }
    }
    box.replaceChildren(...others.map((p) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "picker-profile-row";
      const name = document.createElement("span");
      name.textContent = p.name;
      button.append(avatar(p), name);
      if (p.has_code) {
        button.title = p.encrypted ? "Chiffré, protégé par un mot de passe" : "Protégé par un code";
        button.append(lockIcon(p));
      }
      button.addEventListener("click", () => {
        if (!p.has_code) return open(p);
        chosen = p;
        $("profile-open-name").textContent = p.name;
        $("profile-open-secret").textContent = p.encrypted ? "Mot de passe" : "Code";
        $("profile-open-forgot").hidden = !p.encrypted;
        recover.hidden = true;
        form.hidden = false;
        form.reset();
        showError($("profile-open-error"), "");
        form.code.focus();
      });
      return button;
    }));
    form.onsubmit = (e) => {
      e.preventDefault();
      if (chosen) open(chosen, form.code.value);
    };
    $("profile-open-cancel").onclick = () => {
      form.hidden = true;
      recover.hidden = true;
      chosen = null;
    };
    $("profile-open-forgot").onclick = () => {
      $("profile-recover-name").textContent = chosen.name;
      form.hidden = true;
      recover.hidden = false;
      recover.reset();
      showError($("profile-recover-error"), "");
      recover.key.focus();
    };
    $("profile-recover-cancel").onclick = () => {
      recover.hidden = true;
      form.hidden = false;
    };
    recover.onsubmit = (e) => {
      e.preventDefault();
      recoverProfile(chosen, recover, $("profile-recover-error"));
    };
  }

  // Avis du profil Démo : masqué par son ✕ jusqu'au prochain lancement (il flotte sur la page).
  let demoNoticeClosed = false;
  $("demo-banner-close").onclick = () => {
    demoNoticeClosed = true;
    $("demo-banner").hidden = true;
  };

  function showCurrent(profile, state) {
    $("demo-banner").hidden = !profile.demo || demoNoticeClosed;
    // Un vrai profil existe déjà (D-195) : y revenir, au lieu d'en créer un autre.
    const own = state.profiles.filter((p) => !p.demo);
    $("demo-leave").hidden = own.length > 0;
    $("demo-back").hidden = !own.length;
    if (own.length) {
      $("demo-back").textContent = own.length > 1 ? "Changer de profil" : `Revenir à ${own[0].name}`;
      // Par le menu du profil, qui demande le mot de passe s'il y en a un.
      $("demo-back").onclick = (e) => {
        e.stopPropagation();
        if ($("profile-panel").hidden) toggle.click();
        if (own.length === 1) $("profile-others").querySelector("button").click();
      };
    }
    const toggle = $("profile-toggle");
    toggle.hidden = false;
    avatar(profile, $("profile-avatar"));
    $("profile-name").textContent = profile.name;
    toggle.setAttribute("aria-label", `Profil : ${profile.name}`);
    $("profile-panel-title").textContent = profile.name;
    showOthers(profile, state.profiles);
    // Verrouiller tout de suite, avant de quitter l'ordinateur (D-161). Sans code, le profil se
    // rouvre d'un clic : le bouton dit alors ce qu'il fait vraiment.
    $("profile-lock-text").textContent = profile.has_code ? "Verrouiller" : "Fermer le profil";
    $("profile-lock").addEventListener("click", () => lockProfile());

    // Photo : réduite en vignette 128 px dans le navigateur (l'original ne quitte pas la page),
    // puis envoyée au serveur qui la range dans profils.json.
    const fileInput = $("profile-photo-file");
    const syncPhoto = () => {
      avatar(profile, $("profile-photo-preview"));
      avatar(profile, $("profile-avatar"));
      const inCard = document.querySelector(`#profiles-list li[data-id="${profile.id}"] .avatar`);
      if (inCard) avatar(profile, inCard); // la carte « Profils » de Réglages suit tout de suite
      $("profile-photo-remove").hidden = !profile.photo;
    };
    syncPhoto();
    async function savePhoto(photo) {
      try {
        const updated = await fetch(`/api/profiles/${encodeURIComponent(profile.id)}/photo`, {
          method: "PUT",
          headers: { ...JSON_HEADERS, "X-Profile-Id": profile.id },
          body: JSON.stringify({ photo }),
        }).then(async (res) => {
          const data = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Photo refusée.");
          return data;
        });
        Object.assign(profile, updated);
        syncPhoto();
        showError($("profile-photo-error"), "");
        if (typeof showMessage === "function") showMessage(photo ? "Photo enregistrée." : "Photo retirée.");
      } catch (err) {
        showError($("profile-photo-error"), err.message);
      }
    }
    // Recadrage : un cadre carré (le rond de la pastille y est dessiné) que l'on déplace à la
    // souris ou au doigt et que l'on agrandit avec le curseur. Seule la zone choisie est
    // gardée, réduite à 128 px ; l'original ne quitte pas la page.
    function cropPhoto(file) {
      return new Promise((resolve, reject) => {
        const url = URL.createObjectURL(file);
        const img = new Image();
        img.onerror = () => {
          URL.revokeObjectURL(url);
          reject(new Error("Image illisible."));
        };
        img.onload = () => {
          const dlg = $("dlg-crop");
          const canvas = $("crop-canvas");
          const zoom = $("crop-zoom");
          const ctx = canvas.getContext("2d");
          const view = canvas.width;
          const short = Math.min(img.width, img.height);
          const crop = { cx: img.width / 2, cy: img.height / 2 };
          zoom.value = "1";
          const side = () => short / Number(zoom.value); // côté du carré, en pixels de l'image
          const clamp = () => {
            const half = side() / 2;
            crop.cx = Math.min(img.width - half, Math.max(half, crop.cx));
            crop.cy = Math.min(img.height - half, Math.max(half, crop.cy));
          };
          const paint = (target, size, guide) => {
            clamp();
            const c = target.getContext("2d");
            c.clearRect(0, 0, size, size);
            c.drawImage(img, crop.cx - side() / 2, crop.cy - side() / 2, side(), side(), 0, 0, size, size);
            if (!guide) return;
            c.fillStyle = "rgb(0 0 0 / 50%)"; // hors du rond : ce que la pastille ne montrera pas
            c.beginPath();
            c.rect(0, 0, size, size);
            c.arc(size / 2, size / 2, size / 2 - 2, 0, Math.PI * 2, true);
            c.fill("evenodd");
          };
          const draw = () => paint(canvas, view, true);
          let last = null;
          canvas.onpointerdown = (e) => {
            last = e;
            canvas.setPointerCapture(e.pointerId);
          };
          canvas.onpointermove = (e) => {
            if (!last) return;
            const k = side() / view;
            crop.cx -= (e.clientX - last.clientX) * k * (view / canvas.clientWidth);
            crop.cy -= (e.clientY - last.clientY) * k * (view / canvas.clientHeight);
            last = e;
            draw();
          };
          canvas.onpointerup = canvas.onpointercancel = () => {
            last = null;
          };
          zoom.oninput = draw;
          let result = null;
          $("crop-save").onclick = () => {
            const out = document.createElement("canvas");
            out.width = out.height = 128;
            paint(out, 128, false);
            result = out.toDataURL("image/jpeg", 0.85);
            dlg.close();
          };
          dlg.addEventListener("close", () => {
            URL.revokeObjectURL(url);
            resolve(result);
          }, { once: true });
          draw();
          dlg.showModal();
        };
        img.src = url;
      });
    }
    fileInput.addEventListener("change", async () => {
      const file = fileInput.files[0];
      fileInput.value = "";
      if (!file) return;
      try {
        const photo = await cropPhoto(file);
        if (photo) await savePhoto(photo);
      } catch (err) {
        showError($("profile-photo-error"), err.message);
      }
    });
    $("profile-photo-remove").addEventListener("click", () => savePhoto(null));

    // Nom et code : « Modifier » de la carte Profils (D-154). Le lien du panneau y mène et
    // ouvre le formulaire de son propre profil.
    const edit = $("profile-edit-link");
    edit.hidden = !!profile.demo; // profil Démo : ni code ni nom à changer, il se recrée
    edit.addEventListener("click", () => {
      $("profile-panel").hidePopover?.();
      location.hash = "#reglages";
      // La page Réglages s'affiche à l'événement « hashchange » : formulaire ouvert juste après.
      setTimeout(() => {
        const li = document.querySelector(`#profiles-list li[data-id="${CSS.escape(profile.id)}"]`);
        li?.querySelector("[data-edit]")?.click();
        li?.scrollIntoView({ block: "center", behavior: "smooth" });
      }, 0);
    });
  }

  // --- Carte « Profils » de Réglages : ajouter, modifier, exporter, restaurer, supprimer -------

  function linkButton(text, className, onClick) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = className;
    button.textContent = text;
    button.addEventListener("click", onClick);
    return button;
  }

  // Petit formulaire sous une ligne de la liste (modifier, supprimer) ; un seul ouvert à la fois.
  function openInline(li, build) {
    document.querySelectorAll(".profile-inline").forEach((el) => el.remove());
    const form = document.createElement("form");
    form.className = "profile-inline";
    const error = document.createElement("p");
    error.className = "ko small";
    error.hidden = true;
    build(form, error);
    // Erreur juste au-dessus des boutons, près du champ en cause.
    const buttons = form.querySelector(".picker-actions");
    if (buttons) buttons.before(error);
    else form.append(error);
    li.after(form);
    form.querySelector("input")?.focus();
  }

  function field(label, input) {
    const wrap = document.createElement("label");
    wrap.append(label, input);
    return wrap;
  }

  function input(name, props = {}) {
    return Object.assign(document.createElement("input"), { name, maxLength: 64, autocomplete: "off", ...props });
  }

  function actions(submitText, submitClass = "") {
    const box = document.createElement("div");
    box.className = "picker-actions";
    const cancel = linkButton("Annuler", "", (e) => e.target.closest("form").remove());
    const submit = Object.assign(document.createElement("button"), { type: "submit", textContent: submitText, className: submitClass });
    box.append(cancel, submit);
    return box;
  }

  // « Modifier » (D-154) : le nom, et le code de son propre profil (le poser, le changer ou le
  // retirer, l'ancien redemandé). Le code d'un autre profil ne se change que depuis ce profil
  // (le serveur refuse) ; le renommer demande son code s'il en a un, comme le supprimer.
  function editForm(li, p, profilesList, mine) {
    openInline(li, (form, error) => {
      const name = input("name", { value: p.name, maxLength: 40, required: true });
      form.append(field("Nom", name));
      let current = null;
      let fresh = null;
      // Profil chiffré (D-169) : un mot de passe de 12 caractères au moins, jamais retiré ici
      // (« Ne plus chiffrer » est dans la carte Sécurité).
      const secret = p.encrypted ? "mot de passe" : "code";
      if (mine) {
        if (p.has_code) {
          current = input("current", { type: "password", autocomplete: "current-password" });
          form.append(field(p.encrypted ? "Mot de passe actuel" : "Code actuel", current));
        }
        fresh = input("new", { type: "password", autocomplete: "new-password", minLength: p.encrypted ? 12 : 4, placeholder: p.has_code ? "Vide : inchangé" : "Facultatif" });
        form.append(field(p.has_code ? `Nouveau ${secret}` : "Code", fresh));
      } else {
        if (p.has_code) {
          current = input("code", { type: "password", autocomplete: "current-password", required: true });
          form.append(field(`${p.encrypted ? "Mot de passe" : "Code"} de ${p.name}`, current));
        }
        const note = document.createElement("p");
        note.className = "muted small";
        note.textContent = "Le code se règle depuis ce profil, une fois ouvert.";
        form.append(note);
      }
      const box = actions("Enregistrer");
      if (mine && p.has_code && !p.encrypted) {
        box.prepend(linkButton("Retirer le code", "link", () => {
          if (!current.value) {
            showError(error, "Tape ton code actuel pour le retirer.");
            current.focus();
            return;
          }
          save(null);
        }));
      }
      form.append(box);

      // code : undefined = inchangé, null = retiré, texte = nouveau code.
      async function save(code) {
        const newName = name.value.trim().replace(/\s+/g, " ");
        const renamed = newName !== p.name;
        if (renamed && profilesList.some((o) => o.id !== p.id && o.name.toLocaleLowerCase() === newName.toLocaleLowerCase())) {
          showError(error, "Un profil porte déjà ce nom.");
          return;
        }
        if (code === undefined && !renamed) {
          form.remove(); // rien à enregistrer
          return;
        }
        if (code !== undefined && p.has_code && !current.value) {
          showError(error, `Tape ton ${secret} actuel pour le changer.`);
          current.focus();
          return;
        }
        try {
          // Le code d'abord : un code actuel faux arrête tout, sans nom changé à moitié.
          if (code !== undefined) {
            await send(`/api/profiles/${encodeURIComponent(p.id)}/code`, { method: "PUT", body: { current: current?.value ?? "", new: code } });
          }
          if (renamed) {
            await send(`/api/profiles/${encodeURIComponent(p.id)}`, { method: "PATCH", body: { name: newName, code: mine ? "" : current?.value ?? "" } });
          }
          if (renamed) reloadWith(`Profil ${newName} enregistré.`);
          else reloadWith(code ? (p.encrypted ? "Mot de passe enregistré." : "Code enregistré.") : "Code retiré.");
        } catch (err) {
          showError(error, err.message);
          current?.select();
        }
      }
      form.addEventListener("submit", (e) => {
        e.preventDefault();
        save(fresh?.value ? fresh.value : undefined);
      });
    });
  }

  function deleteForm(li, p) {
    openInline(li, (form, error) => {
      const warning = document.createElement("p");
      warning.className = "delete-warning small";
      warning.textContent = `Le profil ${p.name} et ses données quittent l'app. Une sauvegarde est faite, et sa base est rangée dans la corbeille du dossier des données : rien n'est effacé du disque.`;
      const confirm = input("confirm", { maxLength: 40, required: true, placeholder: p.name });
      form.append(warning, field(`Retape « ${p.name} » pour confirmer`, confirm));
      const code = input("code", { type: "password", autocomplete: "current-password" });
      if (p.has_code) form.append(field(`${p.encrypted ? "Mot de passe" : "Code"} de ${p.name}`, code));
      form.append(actions("Supprimer", "danger"));
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          await send(`/api/profiles/${encodeURIComponent(p.id)}`, { method: "DELETE", body: { confirm: confirm.value, code: code.value } });
          reloadWith(`Profil ${p.name} supprimé.`);
        } catch (err) {
          showError(error, err.message);
        }
      });
    });
  }

  async function exportProfile(p) {
    try {
      const res = await send(`/api/profiles/${encodeURIComponent(p.id)}/export`, { method: "GET", json: false });
      const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? "patrimoine.db";
      const link = document.createElement("a");
      link.href = URL.createObjectURL(await res.blob());
      link.download = name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      if (typeof showMessage === "function") showMessage("Copie de tes données téléchargée.");
    } catch (err) {
      showError($("profile-new-error"), err.message);
    }
  }

  async function addDemo(again = false) {
    try {
      await call("/api/profiles/demo");
      reloadWith(again ? "Profil Démo remis à neuf." : "Profil Démo enregistré.");
    } catch (err) {
      showError($("profile-new-error"), err.message);
    }
  }

  function showManageCard(state) {
    const list = $("profiles-list");
    const current = state.current;
    list.replaceChildren(...state.profiles.map((p) => {
      const li = document.createElement("li");
      li.dataset.id = p.id;
      const name = document.createElement("span");
      name.className = "profile-row-name";
      name.textContent = p.name;
      li.append(avatar(p), name);
      const mine = !!current && p.id === current.id;
      if (mine) {
        // À gauche, collé au nom (le reste de la ligne : les boutons, à droite).
        const tag = document.createElement("span");
        tag.className = "muted small";
        tag.textContent = "(Actif)";
        name.append(tag);
      }
      if (p.has_code) name.append(lockIcon(p));
      const tools = document.createElement("span");
      tools.className = "profile-row-actions";
      if (p.demo) {
        // Profil Démo : tout y est fictif, il se remet à neuf au lieu de s'exporter.
        tools.append(linkButton("Recréer", "link edit", () => addDemo(true)));
      } else {
        const edit = linkButton("Modifier", "link edit", () => editForm(li, p, state.profiles, mine));
        edit.dataset.edit = "";
        tools.append(edit);
        // Exporter : seulement ses propres données (le serveur refuse celles d'un autre).
        if (mine) tools.append(linkButton("Exporter", "link edit", () => exportProfile(p)));
      }
      if (state.profiles.length > 1) tools.append(linkButton("Supprimer", "link", () => deleteForm(li, p)));
      li.append(tools);
      return li;
    }));
    list.hidden = !state.enabled;
    $("profile-demo-add").hidden = state.profiles.some((p) => p.demo);
    $("profile-demo-add").addEventListener("click", () => addDemo());

    const form = $("form-profile-new");
    // Chiffré par défaut (D-169) : mot de passe retapé ; décoché, le profil reste en clair.
    const syncEncrypt = () => {
      for (const el of form.querySelectorAll("[data-encrypt-field] input")) el.required = form.encrypt.checked;
    };
    form.encrypt.addEventListener("change", syncEncrypt);
    syncEncrypt();
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const encrypt = form.encrypt.checked;
      if (encrypt && form.password.value !== form.confirm.value) {
        showError($("profile-new-error"), "Les deux mots de passe sont différents.");
        form.confirm.select();
        return;
      }
      showError($("profile-new-error"), "");
      try {
        const body = encrypt ? { name: form.name.value, encrypt: true, code: form.password.value } : { name: form.name.value };
        const created = await call("/api/profiles", body);
        if (created.recovery_key) await showRecoveryKey(created.recovery_key, created.name);
        reloadWith(`Profil ${created.name} enregistré.`);
      } catch (err) {
        showError($("profile-new-error"), err.message);
      }
    });

    // Restaurer : un fichier .db exporté devient un nouveau profil (jamais par-dessus un autre).
    const restore = $("form-profile-restore");
    // Fichier chiffré (D-168) : mot de passe ou clé de secours ; avec la clé de secours, un
    // nouveau mot de passe. Champs montrés quand le fichier ou le serveur le demande.
    const showSecret = (need) => {
      restore.querySelector("[data-restore=secret]").hidden = false;
      if (need === "new-password") restore.querySelector("[data-restore=new-password]").hidden = false;
    };
    restore.file.addEventListener("change", () => {
      const file = restore.file.files[0];
      if (file && /\.patrimoine$/i.test(file.name)) showSecret("secret");
      if (file && !restore.name.value) {
        restore.name.value = file.name.replace(/\.(db|patrimoine)$/i, "").replace(/^patrimoine-/, "").replace(/-\d{4}-\d{2}-\d{2}$/, "");
      }
    });
    restore.addEventListener("submit", async (e) => {
      e.preventDefault();
      const file = restore.file.files[0];
      if (!file) return;
      const button = restore.querySelector("button[type=submit]");
      button.disabled = true;
      button.setAttribute("aria-busy", "true");
      try {
        const extra = {};
        if (restore.secret.value) extra["X-Restore-Secret"] = encodeURIComponent(restore.secret.value);
        if (restore.new_password.value) extra["X-Restore-New-Password"] = encodeURIComponent(restore.new_password.value);
        const restored = await send(`/api/profiles/restore?name=${encodeURIComponent(restore.name.value)}`, { raw: await file.arrayBuffer(), extra });
        // Copie rechiffrée (D-168) : nouvelle clé de secours, montrée une seule fois.
        if (restored.recovery_key) await showRecoveryKey(restored.recovery_key, restored.name);
        reloadWith(restored.recovery_from_export
          ? `Profil ${restored.name} restauré. Sa clé de secours est celle du jour de l'export : si tu l'as changée depuis, refais-en une dans Réglages, carte Sécurité.`
          : `Profil ${restored.name} restauré.`);
      } catch (err) {
        if (err.need) showSecret(err.need);
        showError($("profile-restore-error"), err.message);
      } finally {
        button.disabled = false;
        button.removeAttribute("aria-busy");
      }
    });
  }

  // Pour la carte Sécurité (web/app/securite.js), qui montre les mêmes formulaires et la même
  // fenêtre de clé de secours.
  window.patrimoineProfils = { send, call, showError, reloadWith, openInline, field, input, actions, linkButton, showRecoveryKey };

  (async () => {
    let state = { enabled: false, profiles: [], current: null };
    try {
      const res = await fetch("/api/profiles");
      if (accessLost(res)) return;
      if (res.ok) state = await res.json();
    } catch {
      // serveur injoignable : app.js affichera son propre message
    }
    if (state.enabled && !state.current) {
      // Fond et mot d'accueil choisis (D-134) : posés avant d'afficher l'écran, sans éclair du
      // fond par défaut. Lecture en échec : l'écran s'affiche avec le fond du thème.
      await window.patrimoineAccueil?.ready;
      showPicker(state);
      return;
    }
    takeLockReason(); // session encore ouverte (autre onglet) : la phrase ne sert plus
    const current = state.enabled ? state.current : null;
    window.patrimoineProfile = current;
    // Le profil « Principal » garde les réglages d'avant les profils.
    window.patrimoinePrefPrefix = current && current.id !== "principal" ? `patrimoine.${current.id}.` : "patrimoine.";
    if (current) {
      showCurrent(current, state);
      window.patrimoineInactivite?.start(state.lock_minutes, (minutes) =>
        lockProfile(`Profil verrouillé après ${minutes} min sans activité.`));
    }
    showManageCard(state);
    await window.patrimoinePrefs.load(state); // avant la page, qui les lit dès son chargement
    loadApp();
  })();
})();
