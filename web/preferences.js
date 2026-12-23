// Réglages de la page (D-183) : disposition, filtre, projection, repères fiscaux… Gardés dans la
// base du profil, donc chiffrés avec elle, jamais dans le navigateur, qui écrirait en clair sur
// le disque. Lus une fois avant de charger la page (profiles.js), puis renvoyés à chaque changement.
window.patrimoinePrefs = (() => {
  let values = {};
  const dirty = new Set();
  let sending = false;
  let ready = false; // lecture réussie : sans elle, rien n'est envoyé, pour ne pas écraser la base

  function headers() {
    const h = { "Content-Type": "application/json" };
    if (window.patrimoineProfile) h["X-Profile-Id"] = window.patrimoineProfile.id;
    if (window.patrimoineInactivite?.idle()) h["X-Idle"] = "1";
    return h;
  }

  // keepalive : l'envoi se termine même si la page se recharge (64 Ko au plus, limite du navigateur).
  function put(changes) {
    const body = JSON.stringify({ values: changes });
    return fetch("/api/preferences", { method: "PUT", headers: headers(), body, keepalive: body.length < 20000 });
  }

  // Un seul envoi à la fois : deux changements rapprochés ne peuvent pas arriver dans le désordre.
  async function flush() {
    if (sending) return;
    sending = true;
    while (dirty.size) {
      const keys = [...dirty];
      dirty.clear();
      try {
        const res = await put(Object.fromEntries(keys.map((k) => [k, values[k]])));
        if (res.status >= 500) throw new Error("réglages non enregistrés");
      } catch {
        for (const k of keys) dirty.add(k); // app injoignable ou occupée : renvoyés au prochain changement
        break;
      }
    }
    sending = false;
  }

  // Page quittée pendant un envoi : ce qui restait à envoyer part quand même.
  window.addEventListener("pagehide", () => {
    if (!dirty.size) return;
    put(Object.fromEntries([...dirty].map((k) => [k, values[k]]))).catch(() => {});
    dirty.clear();
  });

  const RETIRED = ["import"]; // colonnes d'import d'avant D-162 : plus lues, seulement retirées

  // Réglages d'avant D-183, rangés dans le navigateur : repris une fois dans la base du profil
  // ouvert, puis retirés. Ceux d'un profil qui n'existe plus sont retirés aussi ; ceux d'un autre
  // profil attendent qu'il soit ouvert.
  async function adoptBrowser(known, state) {
    const prefix = window.patrimoinePrefPrefix;
    const ids = new Set(state.profiles.map((p) => p.id));
    const mine = [];
    const found = {};
    for (const name of Object.keys(localStorage)) {
      if (!name.startsWith("patrimoine.")) continue;
      if (RETIRED.some((k) => name === prefix + k)) {
        mine.push(name);
        continue;
      }
      const key = known.find((k) => name === prefix + k);
      if (key) {
        mine.push(name);
        try {
          const value = JSON.parse(localStorage.getItem(name));
          if (!(key in values) && value && typeof value === "object" && !Array.isArray(value)) found[key] = value;
        } catch {
          // réglage illisible : retiré, la page reprend sa valeur par défaut
        }
        continue;
      }
      if (!state.enabled) continue;
      const names = [...known, ...RETIRED];
      const rest = name.slice("patrimoine.".length);
      // Sans identifiant : profil « Principal ». Sinon, ce qui précède le nom du réglage.
      const owner = names.includes(rest) ? "principal" : names.map((k) => (rest.endsWith(`.${k}`) ? rest.slice(0, -k.length - 1) : "")).find(Boolean);
      if (owner && !ids.has(owner)) localStorage.removeItem(name);
    }
    if (Object.keys(found).length) {
      const res = await put(found);
      if (!res.ok) return; // rien n'est retiré tant que la base ne les a pas
      Object.assign(values, found);
    }
    for (const name of mine) localStorage.removeItem(name);
  }

  async function load(state) {
    try {
      const res = await fetch("/api/preferences", { headers: headers() });
      if (!res.ok) return;
      const data = await res.json();
      values = data.values;
      ready = true;
      if (data.adopt) await adoptBrowser(data.keys, state);
    } catch {
      // serveur injoignable ou stockage refusé : valeurs par défaut
    }
  }

  function set(key, value) {
    const copy = JSON.parse(JSON.stringify(value)); // figé : l'objet de la page continue de changer
    if (JSON.stringify(values[key]) === JSON.stringify(copy)) return;
    values[key] = copy;
    if (!ready) return;
    dirty.add(key);
    flush();
  }

  return { load, set, get: (key) => (values[key] ? JSON.parse(JSON.stringify(values[key])) : {}) };
})();
