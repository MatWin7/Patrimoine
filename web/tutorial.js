// Tutoriel de premier lancement (D-099, refait en D-190) : l'accueil crée le profil, puis quatre
// étapes sur les vrais formulaires : comptes, placements, protection, la suite. Il se lance seul
// quand le profil ouvert est vide et que le tutoriel n'a été ni fini ni quitté ; ce qui est fait se
// déduit des données, rien d'autre n'est retenu en route. « Fini » ou « quitté » est gardé dans le
// profil (profils.json). La carte « Pour bien démarrer » reprend ce qui manque.
(() => {
  const $ = (id) => document.getElementById(id);
  const dialog = $("dlg-tutorial");
  const store = {
    get(storage, key) {
      try {
        return window[storage].getItem(key);
      } catch {
        return null;
      }
    },
    set(storage, key, value) {
      try {
        if (value === null) window[storage].removeItem(key);
        else window[storage].setItem(key, value);
      } catch {
        // stockage refusé (navigation privée) : le tutoriel reviendra, rien de grave
      }
    },
  };

  const profile = () => window.patrimoineProfile ?? null;
  const isEmpty = () => !lists.accounts.length && !lists.assets.length && !lists.operations.length;
  // Premier lancement (aucun profil encore), ou depuis le profil Démo : on crée alors le vrai profil.
  const inDemo = () => Boolean(profile()?.demo);
  const canCreateProfile = () => (!profile() && isEmpty()) || inDemo();

  async function markDone() {
    if (!profile() || profile().tutorial_done) return;
    const updated = await api(`/api/profiles/${encodeURIComponent(profile().id)}`, {
      method: "PATCH",
      body: JSON.stringify({ tutorial_done: true }),
    });
    Object.assign(profile(), updated);
  }

  // --- Petits éléments --------------------------------------------------------------------

  function el(tag, props = {}, ...children) {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  }

  function tip(text) {
    const button = el("button", { type: "button", className: "tip", textContent: "?" });
    button.dataset.tip = text;
    button.setAttribute("aria-label", "Plus d'infos");
    return button;
  }

  // --- Étapes -----------------------------------------------------------------------------
  // Chaque étape : titre, une ligne, une infobulle pour le détail, et sa zone d'action. `body`
  // rend le bouton principal ({ label, action } ou { label, submit }) ; `optional` : « Passer l'étape ».

  // Ferme le tutoriel le temps d'utiliser un vrai formulaire, le rouvre quand celui-ci se ferme.
  function useDialog(id, open) {
    dialog.close();
    $(id).addEventListener("close", () => show(index), { once: true });
    open();
  }

  const linkButton = (label, action) => {
    const button = el("button", { type: "button", className: "link-plain", textContent: label });
    button.addEventListener("click", action);
    return button;
  };

  const sideButton = (label, action) => {
    const button = el("button", { type: "button", className: "secondary", textContent: label });
    button.addEventListener("click", action);
    return button;
  };

  // Un choix de l'étape : ce que c'est, une ligne, et ses boutons à droite.
  const choice = (title, text, ...actions) =>
    el("section", { className: "tutorial-choice" }, el("div", {}, el("h3", {}, ...[title].flat()), el("p", { className: "muted small" }, text)), ...actions);

  const openDemo = async () => {
    try {
      const created = await api("/api/profiles/demo", { method: "POST" });
      await api(`/api/profiles/${encodeURIComponent(created.id)}/open`, { method: "POST", body: "{}" });
      location.reload();
    } catch (err) {
      showMessage(err.message, true);
    }
  };

  // Accueil : seulement quand il y a un profil à créer.
  const WELCOME = {
    title: "Bienvenue",
    text: "Tes données restent sur cet ordinateur, et l'app ne peut passer aucun ordre.",
    tip: "Sur Internet, l'app ne demande que des informations publiques (cours, taux, indices), sans montant, quantité ni adresse. Elle est en lecture seule : elle ne peut rien acheter ni virer.",
    body(box) {
      const form = el("form", { id: "form-tutorial-profile", className: "tutorial-form" });
      const encrypt = el("input", { name: "encrypt", type: "checkbox", checked: true });
      const secretTip = tip("Le code évite les regards curieux dans l'app. Il ne chiffre pas les données : le fichier de la base reste lisible sur l'ordinateur. Code oublié : celui qui a installé l'app le retire dans le terminal.");
      const secretLabel = el("span", { className: "lab" }, "Code (facultatif)", secretTip);
      const secret = el("input", { name: "code", type: "password", minLength: 4, maxLength: 64, autocomplete: "new-password" });
      const again = el("input", { name: "confirm", type: "password", minLength: 12, maxLength: 64, autocomplete: "new-password" });
      const againLabel = el("label", {}, "Confirmer le mot de passe", again);
      // Chiffré par défaut (D-169) : mot de passe de 12 caractères au moins, clé de secours à noter.
      const sync = () => {
        const on = encrypt.checked;
        secretLabel.firstChild.textContent = on ? "Mot de passe (12 caractères au moins)" : "Code (facultatif)";
        secret.minLength = on ? 12 : 4;
        secret.required = on;
        again.required = on;
        againLabel.hidden = !on;
        secretTip.hidden = on;
      };
      encrypt.addEventListener("change", sync);
      const error = el("p", { className: "ko small", hidden: true, role: "alert" });
      form.append(
        el("label", {}, "Ton prénom", el("input", { name: "name", required: true, maxLength: 40, autocomplete: "given-name" })),
        el("label", { className: "check" }, encrypt, "Chiffrer mes données", tip("La base est chiffrée (AES-256) : sans le mot de passe, le fichier ne se lit pas, même copié ailleurs. Une clé de secours à noter te sera donnée ; sans mot de passe ni clé, les données sont perdues. Décoché, le fichier reste en clair, avec un code facultatif contre les regards curieux.")),
        el("label", {}, secretLabel, secret),
        againLabel,
        error,
      );
      sync();
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (encrypt.checked && secret.value !== again.value) {
          error.textContent = "Les deux mots de passe sont différents.";
          error.hidden = false;
          again.select();
          return;
        }
        try {
          const created = await api("/api/profiles", {
            method: "POST",
            body: JSON.stringify({ name: form.name.value, code: secret.value || null, adopt_empty: !inDemo(), encrypt: encrypt.checked }),
          });
          // Clé de secours : notée avant que la page ne se recharge (elle ne sera plus montrée).
          if (created.recovery_key) await window.patrimoineProfils.showRecoveryKey(created.recovery_key, created.name);
          if (inDemo()) {
            // Depuis la démo, le nouveau profil est à côté : on l'ouvre (le code saisi sert ici).
            await api(`/api/profiles/${encodeURIComponent(created.id)}/open`, {
              method: "POST",
              body: JSON.stringify({ code: secret.value || "" }),
            });
          }
          location.reload(); // la page repart sur le nouveau profil, vide : les étapes s'ouvrent
        } catch (err) {
          error.textContent = frenchError(err.message);
          error.hidden = false;
        }
      });
      box.append(form);
      if (!inDemo()) box.append(linkButton("Essayer d'abord avec des données fictives", openDemo));
      return { submit: form, label: "Créer mon profil" };
    },
  };

  // --- Comptes et placements : ce qui est fait, ce qui manque -------------------------------

  // Actif sans aucune opération : créé, mais on ne sait pas encore combien il en détient.
  const pendingAsset = () => lists.assets.findLast((a) => !lists.operations.some((op) => op.asset_id === a.id));
  const heldAssets = () => lists.assets.filter((a) => lists.operations.some((op) => op.asset_id === a.id));
  // Un livret n'a ni actif ni achat : son solde se saisit avec le compte.
  const onlySavings = () => lists.accounts.length > 0 && lists.accounts.every((a) => a.kind === "livret");
  // Un compte qui peut contenir cet actif (`accepts`, D-189).
  const accountFor = (asset) => lists.accounts.find((a) => acceptsAsset(a, asset));

  const importStatement = () => {
    goTo("import", lists.accounts.length ? "Choisis le compte et ton fichier : l'aperçu te guide." : "Sans compte, seuls les relevés Trade Republic et Binance s'importent. Pour un autre fichier, ajoute d'abord un compte.");
  };

  // Saisie de ce qui est détenu aujourd'hui, le compte et l'actif déjà choisis.
  function enterHolding(asset) {
    goTo("saisie", `Indique ce que tu détiens de « ${asset.name} », puis enregistre : le tutoriel revient.`);
    const form = newOperation;
    const choose = (name, value) => {
      form.elements[name].value = value;
      form.elements[name].dispatchEvent(new Event("change"));
    };
    choose("account_id", accountFor(asset).id);
    choose("op_type", "solde_initial");
    choose("asset_id", asset.id);
  }

  function manualChoice() {
    const asset = pendingAsset();
    const addAsset = (label) => sideButton(label, () => useDialog("dlg-asset", () => openAsset()));
    const addAccount = () => show(STEPS.indexOf(ACCOUNTS));
    if (!lists.accounts.some((a) => a.kind !== "livret")) {
      return choice("Saisir à la main", "Il faut d'abord un compte qui peut contenir des placements.", sideButton("Ajouter un compte", addAccount));
    }
    if (asset && !accountFor(asset)) {
      return choice("Saisir à la main", `Aucun de tes comptes ne peut contenir « ${asset.name} ».`, sideButton("Ajouter un compte", addAccount), addAsset("Autre actif"));
    }
    if (asset) return choice("Saisir à la main", `Reste à dire combien tu détiens de « ${asset.name} ».`, sideButton("Indiquer", () => enterHolding(asset)), addAsset("Autre actif"));
    return choice("Saisir à la main", "Un actif (ETF, action, crypto, fonds euros…), puis combien tu en détiens.", addAsset("Ajouter un actif"));
  }

  // Deux comptes ne portent pas le même nom : « Livret », puis « Livret 2 ».
  function freeName(label) {
    const taken = new Set(lists.accounts.map((a) => a.name));
    let name = label;
    for (let n = 2; taken.has(name); n += 1) name = `${label} ${n}`;
    return name;
  }

  const QUICK_KINDS = ["pea", "cto", "assurance_vie", "per", "livret", "crypto", "immobilier", "autre"];

  const ACCOUNTS = {
    title: "Tes comptes",
    text: "Ajoute chaque enveloppe que tu possèdes, comme chez ta banque ou ton courtier.",
    tip: "Le type du compte règle les champs utiles et les repères fiscaux. Pour un livret, le solde suffit.",
    body(box, next) {
      if (lists.accounts.length) {
        box.append(
          el("ul", { className: "start-list" }, ...lists.accounts.map((a) =>
            el("li", {}, el("span", { className: "ok", textContent: "✓" }), el("span", { textContent: a.name }), el("span", { className: "muted small", textContent: a.name === KINDS[a.kind] ? "" : KINDS[a.kind] ?? "" }), linkButton("Modifier", () => useDialog("dlg-account", () => openAccount(a)))))),
        );
      }
      box.append(el("div", { className: "presets", role: "group", ariaLabel: "Ajouter un compte" }, ...QUICK_KINDS.map((kind) => {
        const button = el("button", { type: "button", className: "chip", textContent: `+ ${KINDS[kind]}` });
        button.addEventListener("click", () => useDialog("dlg-account", () => openAccount(null, { kind, name: kind === "autre" ? "" : freeName(KINDS[kind]) })));
        return button;
      })));
      return lists.accounts.length ? next() : null;
    },
  };

  const HOLDINGS = {
    title: "Tes placements",
    text: "Importe un relevé, ou saisis ce que tu détiens aujourd'hui.",
    tip: "Ce que tu détiens aujourd'hui suffit pour suivre la valeur. Avec l'historique complet des achats, importé ou saisi, l'app calcule aussi la performance passée et les plus-values.",
    body(box, next) {
      const held = heldAssets();
      if (held.length) {
        const names = held.slice(0, 3).map((a) => a.name).join(", ");
        box.append(el("p", { className: "small" }, el("span", { className: "ok", textContent: "✓ " }), held.length > 3 ? `${names} et ${held.length - 3} de plus` : names));
      } else if (onlySavings()) {
        box.append(el("p", { className: "small" }, el("span", { className: "ok", textContent: "✓ " }), "Un livret n'a besoin que de son solde : rien d'autre à saisir."));
      }
      box.append(
        choice("Importer un relevé", "Le fichier CSV de ton courtier ou de ta plateforme crypto.", sideButton("Importer", importStatement)),
        manualChoice(),
      );
      return held.length || onlySavings() ? next() : null;
    },
  };

  const PROTECT = {
    title: "Protéger tes données",
    text: "L'app garde une copie par jour d'utilisation, sur cet ordinateur.",
    tip: "Ces copies protègent d'une erreur, pas d'une panne ou d'un vol de l'ordinateur : pour cela, il en faut une ailleurs.",
    body(box, next) {
      const zone = el("div", { className: "tutorial-body" }, el("p", { className: "muted small" }, "Chargement…"));
      box.append(zone, linkButton("Ce qui sort de cet ordinateur", openOutbound));
      fillProtect(zone);
      return next();
    },
  };

  async function fillProtect(zone) {
    let info;
    try {
      info = await api("/api/about");
    } catch {
      zone.replaceChildren(el("p", { className: "muted small" }, "Ces choix se font aussi dans Réglages."));
      return;
    }
    zone.replaceChildren(copyChoice(info.backups, zone), updatesChoice(info.updates));
  }

  function copyChoice(backups, zone) {
    const title = ["Copie sur un autre disque", tip("Un dossier sur une clé USB ou un disque externe. Écris son chemin complet : /Volumes/MaCle/Patrimoine sur Mac, D:\\Patrimoine sous Windows. Il se change dans Réglages, carte « Général ».")];
    if (backups.copy_dir) return choice([title[0]], `✓ ${backups.copy_dir}`);
    const form = el("form", { className: "tutorial-inline" });
    const input = el("input", { name: "folder", required: true, maxLength: 400, autocomplete: "off", spellcheck: false, placeholder: "Chemin du dossier", ariaLabel: "Dossier de la copie" });
    const error = el("p", { className: "ko small", hidden: true, role: "alert" });
    form.append(input, el("button", { type: "submit", className: "secondary", textContent: "Copier ici" }));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        renderSettings(await api("/api/settings", { method: "PUT", body: JSON.stringify({ backup_copy_dir: input.value.trim() }) }));
        await fillProtect(zone);
      } catch (err) {
        error.textContent = frenchError(err.message);
        error.hidden = false;
      }
    });
    const section = choice(title, backups.copy_error ?? "Pour retrouver tes données si l'ordinateur tombe en panne.");
    section.append(form, error);
    return section;
  }

  function updatesChoice(enabled) {
    const title = ["Nouvelles versions", tip("Une fois par jour au plus, l'app demande à GitHub le numéro de la dernière version, sans rien envoyer d'autre. Elle prévient seulement : c'est toi qui télécharges.")];
    if (enabled !== null) return choice([title[0]], enabled ? "✓ L'app te préviendra." : "✓ Aucun avis. Ce choix se change dans Réglages.");
    // Seul ce choix se redessine : un chemin en cours de saisie au-dessus est gardé.
    const answer = (yes) => async () => {
      await chooseUpdates(yes);
      const info = await api("/api/about").catch(() => null);
      if (info) section.replaceWith(updatesChoice(info.updates));
    };
    const section = choice(title, "Te prévenir quand une nouvelle version sort ?", el("div", { className: "tutorial-answers" }, sideButton("Oui", answer(true)), sideButton("Non", answer(false))));
    return section;
  }

  const NEXT = {
    title: "Et maintenant ?",
    text: "Ce qui te servira au fil des mois.",
    tip: "Ce tutoriel se rouvre depuis Réglages (roue dentée), carte « Aide ».",
    body(box) {
      const lines = [
        ["Gérer", "Ajoute tes nouveaux achats et versements, ou programme ceux qui reviennent chaque mois."],
        ["Santé des données", "Le cœur en haut à droite signale ce qui fausse un calcul, et où le corriger."],
        ["Réorganiser", "En bas de la Vue d'ensemble : masque les onglets et déplace les cartes."],
      ];
      if (lists.assets.some(isManual)) lines.splice(1, 0, ["Valeurs sans cours", "Fonds euros, immobilier : mets leur valeur à jour de temps en temps, dans Gérer."]);
      box.append(el("dl", { className: "tutorial-tour" }, ...lines.flatMap(([name, text]) => [el("dt", {}, name), el("dd", {}, text)])));
      if (startCardWanted()) box.append(el("p", { className: "muted small" }, "Ce que tu as passé t'attend dans « Pour bien démarrer », sur la Vue d'ensemble."));
      return { action: finish, label: "Terminer" };
    },
  };

  const STEPS = [ACCOUNTS, HOLDINGS, PROTECT, NEXT];

  // --- Comment ça marche et Ce qui sort de cet ordinateur (D-131) ---------------------------
  // Lu sur cet ordinateur par /api/about, sans réseau : dossier des données, sauvegardes du
  // profil ouvert, choix des mises à jour, liste des services joints et leur compteur.

  const inWindow = new URLSearchParams(location.search).has("fenetre");

  function howBlocks(info) {
    const block = (title, tipText, line, detail) =>
      el("section", { className: "how-block" }, el("h3", {}, title, " ", tip(tipText)), el("p", {}, line), ...(detail ? [detail] : []));
    const detail = (...parts) => el("p", { className: "muted small" }, ...parts);

    const folder = detail(el("span", { className: "how-path", textContent: info.data_dir }));
    if (inWindow) {
      const open = el("button", { type: "button", className: "link-plain", textContent: "Ouvrir" });
      open.addEventListener("click", async () => {
        const res = await api("/api/window/folder", { method: "POST" }).catch(() => ({}));
        if (!res.done) showMessage("Le dossier des données n'a pas pu être ouvert.", true);
      });
      folder.append(" ", open);
    }

    const b = info.backups;
    const copy = b.copy_error
      ? el("span", { className: "warn", textContent: b.copy_error })
      : b.copy_dir
        ? `Autre disque : ${b.copy_dir}`
        : "Autre disque : pas encore (Réglages, carte Général)";
    const backups = detail(b.last ? `Dernière : ${frDate(b.last)}` : "Première copie au prochain lancement", " · ", copy);

    const UPDATES = { true: "avis activé", false: "avis coupé", null: "avis pas encore choisi" };

    return [
      block(
        "Tes données",
        "Une base par profil, dans ce dossier. Ni cloud, ni compte, ni télémétrie. Le code d'un profil évite les regards curieux mais ne chiffre pas la base.",
        "Sur cet ordinateur, nulle part ailleurs.",
        folder,
      ),
      block(
        "Sauvegardes",
        `Copie relue de chaque base au lancement puis chaque heure (une par jour au plus), dans le dossier « sauvegardes ». Gardées : les ${b.keep} dernières, une par mois sur ${b.months} mois et une par an. Une copie sur un autre disque ou une clé USB survit à une panne : carte Réglages.`,
        "Une copie par jour d'utilisation, vérifiée.",
        backups,
      ),
      block(
        "Mises à jour",
        "Si tu l'as accepté, l'app demande à GitHub, une fois par jour au plus, le numéro de la dernière version. Elle prévient seulement : tu télécharges la nouvelle version toi-même, tes données restent dans leur dossier.",
        "L'app prévient, tu télécharges.",
        detail(`Version ${info.version} · ${UPDATES[info.updates]}`),
      ),
      block(
        "Ce que tu peux changer",
        "Comptes, actifs et opérations se corrigent ou se suppriment à tout moment ; supprimer un compte ou un actif fait d'abord une sauvegarde. Onglets : « Réorganiser » dans la Vue d'ensemble. Réglages, mises à jour et profils : cartes de Gérer.",
        "Tout se corrige, à tout moment.",
        detail("Gérer : saisies · Roue dentée : réglages · Vue d'ensemble : Réorganiser"),
      ),
    ];
  }

  async function fillHow(box) {
    try {
      box.replaceChildren(...howBlocks(await api("/api/about")));
    } catch {
      box.replaceChildren(el("p", { className: "muted small" }, "Repères indisponibles pour l'instant."));
    }
  }

  let sortBound = false;
  async function openOutbound() {
    let info;
    try {
      info = await api("/api/about");
    } catch (err) {
      return showMessage(err.message, true);
    }
    const o = info.outbound;
    if (!sortBound) {
      bindSortable("outbound-table", ["count"]); // app.js se charge après ce script
      sortBound = true;
    }
    $("outbound-never").textContent = o.never_sent;
    $("outbound-seen").dataset.tip = o.seen_anyway;
    $("outbound-outside").textContent = o.outside_app;
    const refused = $("outbound-refused");
    refused.hidden = !o.refused;
    refused.textContent = `Bloquées depuis le lancement : ${o.refused} requête(s) vers une adresse non déclarée.`;
    fillSortable(
      "outbound-table",
      o.services,
      (s) => {
        const name = cell(s.name);
        name.append(" ", tip(`Pour t'en passer : ${s.stop} Adresse : ${s.hosts.join(", ")}.`));
        const count = cell(s.count ? `${s.count} · à ${formatTime(s.last_at)}` : "aucune", "num");
        if (s.last_at) count.title = `Dernière à ${formatTime(s.last_at)}`;
        return rowOf(name, cell(s.purpose), cell(s.sent), cell(s.when), count);
      },
      "",
    );
    const outbound = $("dlg-outbound");
    if (!outbound.open) outbound.showModal();
  }

  for (const button of document.querySelectorAll("[data-outbound-open]")) button.addEventListener("click", openOutbound);

  // Carte « Aide » de Réglages : relue à chaque ouverture de la page (dernière sauvegarde, réglages changés).
  const refreshHowCard = () => {
    if (location.hash === "#reglages") fillHow($("how-blocks"));
  };
  window.addEventListener("hashchange", refreshHowCard);
  document.addEventListener("patrimoine:data", refreshHowCard, { once: true });

  // --- Fenêtre ----------------------------------------------------------------------------

  let index = 0; // -1 : accueil
  let shown = ""; // ce que la fenêtre montre des données, au dernier affichage
  const snapshot = () => JSON.stringify([lists.accounts.map((a) => [a.id, a.name, a.kind]), lists.assets.map((a) => [a.id, a.name, a.asset_class]), lists.operations.length]);
  let waiting = null; // nombre d'opérations avant une saisie ou un import, faits hors de la fenêtre

  // Ferme la fenêtre et amène sur la saisie ou l'import de « Gérer ».
  function goTo(mode, hint) {
    waiting = lists.operations.length;
    dialog.close();
    location.hash = "#gerer";
    requestAnimationFrame(() => {
      document.dispatchEvent(new CustomEvent("operationmode", { detail: mode }));
      showMessage(hint, "info");
    });
  }

  // Parti ailleurs sans rien enregistrer : une opération saisie plus tard ne rouvre pas la fenêtre.
  window.addEventListener("hashchange", () => {
    if (location.hash !== "#gerer") waiting = null;
  });

  // La démo se propose tant que le profil est vide et qu'elle n'existe pas (D-153).
  async function demoWanted() {
    if (inDemo() || !isEmpty()) return false;
    try {
      const res = await api("/api/profiles");
      return !(res.profiles ?? []).some((p) => p.demo);
    } catch {
      return false;
    }
  }

  // Croix ou « Terminer » : le tutoriel ne reviendra plus seul. À l'accueil, il n'y a pas
  // encore de profil où le retenir : il reviendra au prochain lancement.
  async function quit() {
    dialog.close();
    if (index >= 0) await markDone().catch((err) => showMessage(err.message, true));
  }

  async function finish() {
    location.hash = "#apercu";
    await quit();
  }

  function show(i) {
    index = i;
    shown = snapshot();
    waiting = null;
    const step = i < 0 ? WELCOME : STEPS[i];
    const box = el("div", { className: "tutorial-body" });
    const goNext = () => show(i + 1);
    const primary = step.body(box, () => ({ action: goNext, label: "Suivant" }));

    const footer = el("div", { className: "form-actions tutorial-actions" });
    if (i > 0) {
      const back = el("button", { type: "button", textContent: "Précédent" });
      back.addEventListener("click", () => show(i - 1));
      footer.append(back);
    }
    if (primary) {
      const go = el("button", { type: primary.submit ? "submit" : "button", className: "primary", textContent: primary.label });
      if (primary.submit) go.setAttribute("form", primary.submit.id);
      else go.addEventListener("click", primary.action);
      footer.append(go);
    } else {
      const skip = el("button", { type: "button", textContent: "Passer l'étape" });
      skip.addEventListener("click", goNext);
      footer.append(skip);
    }

    $("tutorial-title").textContent = step.title;
    $("tutorial-text").replaceChildren(step.text, " ", tip(step.tip));
    $("tutorial-step").textContent = i < 0 ? "" : `Étape ${i + 1} sur ${STEPS.length}`;
    $("tutorial-content").replaceChildren(box, footer);
    if (!dialog.open) dialog.showModal();
    // Le curseur dans le premier champ, sinon sur l'action de l'étape : jamais sur la croix (D-195).
    const fields = [...box.querySelectorAll("input:not([type=hidden], [type=checkbox]), select")];
    (fields.find((f) => f.checkVisibility()) ?? footer.lastElementChild).focus();
  }

  const start = () => show(canCreateProfile() ? -1 : 0);

  $("tutorial-open").addEventListener("click", start);
  $("demo-leave").addEventListener("click", start); // bandeau du profil Démo : créer son vrai profil
  dialog.querySelector("[data-close]").addEventListener("click", quit);
  dialog.addEventListener("cancel", (e) => e.preventDefault()); // Échap sans effet (data-hold, D-192)

  // --- Carte « Pour bien démarrer » (Vue d'ensemble) -----------------------------------------
  // Deux cases cochées d'après les données, qui rouvrent l'étape du tutoriel. Elle disparaît quand
  // elles le sont toutes, ou par « Masquer » (gardé dans ce navigateur, par profil). Jamais dans le
  // profil Démo.
  const HIDE_KEY = "demarrer-masque";
  const hideKey = () => `${window.patrimoinePrefPrefix ?? "patrimoine."}${HIDE_KEY}`;

  const startCardWanted = () =>
    !inDemo() &&
    !onlySavings() && // un livret seul est complet : rien à réclamer
    !(lists.accounts.length && heldAssets().length) &&
    store.get("localStorage", hideKey()) !== "1";

  function renderStartCard() {
    const card = $("card-start");
    const steps = [
      { label: "Tes comptes", done: lists.accounts.length > 0, step: ACCOUNTS },
      { label: "Tes placements", done: heldAssets().length > 0, step: HOLDINGS },
    ];
    card.hidden = !startCardWanted();
    if (card.hidden) return;
    demoWanted().then((wanted) => { $("start-demo").hidden = !wanted; });
    $("start-list").replaceChildren(
      ...steps.map((s) => {
        const li = el("li", { className: s.done ? "done" : "" }, el("span", { className: s.done ? "ok" : "muted", textContent: s.done ? "✓" : "○" }), el("span", { textContent: s.label }));
        if (!s.done) li.append(linkButton("Reprendre", () => show(canCreateProfile() ? -1 : STEPS.indexOf(s.step))));
        return li;
      }),
    );
  }
  $("start-hide").addEventListener("click", () => {
    store.set("localStorage", hideKey(), "1");
    $("card-start").hidden = true;
  });
  $("start-demo").addEventListener("click", openDemo);
  document.addEventListener("patrimoine:data", renderStartCard);

  // Premier chargement des données : lancement automatique si le profil est vide.
  let first = true;
  document.addEventListener("patrimoine:data", () => {
    if (first) {
      first = false;
      if (!profile()?.tutorial_done && isEmpty() && !dialog.open) start();
      return;
    }
    // Un formulaire vient d'enregistrer : la fenêtre, déjà rouverte, se met à jour.
    if (dialog.open && snapshot() !== shown) return show(index);
    // Opération saisie ou importée pendant que la fenêtre était fermée : retour aux placements.
    if (waiting !== null && !dialog.open && lists.operations.length > waiting) show(STEPS.indexOf(HOLDINGS));
  });
})();
