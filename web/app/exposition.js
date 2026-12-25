// --- Exposition géographique (D-156) -------------------------------------------------------
// Carte du monde de l'onglet Visualisations, d'après `exposure` de /api/portfolio (suit le
// filtre de lignes), et répartition par pays dans la fiche d'un actif (/api/geo).
// Fond de carte : web/vendor/monde.json (tracés SVG fabriqués par scripts/carte_du_monde.py),
// lu sur ce serveur : aucune requête vers un autre site.

const SVG_NS = "http://www.w3.org/2000/svg";
const GEO_ZONES = new Set(["EZ", "ZZ"]); // zone euro, monde : pas de tracé sur la carte
let worldMap = null; // promesse du fond de carte, chargé une fois
let geoRef = null; // pays, modèles d'indices, répartition de chaque actif
const GEO_KEY = "exposition";
const geoPref = loadPref(GEO_KEY, { level: "pays" }); // pays ou continent

function loadWorldMap() {
  worldMap ??= fetch("vendor/monde.json").then((r) => {
    if (!r.ok) throw new Error("Fond de carte illisible. Recharge la page.");
    return r.json();
  });
  return worldMap;
}

// Teinte d'un pays : plus la part est grande, plus le bleu est foncé (racine carrée, pour que
// les petites parts restent visibles à côté des États-Unis).
function geoShade(pct, max) {
  const t = max > 0 ? Math.sqrt(pct / max) : 0;
  return `color-mix(in srgb, var(--accent) ${Math.round(18 + t * 82)}%, var(--surface))`;
}

function geoTipText(row) {
  const part = row.share === null || row.share === undefined ? "" : ` · ${formatDecimal(row.share)} %`;
  return `${row.name}${part} · ${formatDecimal(row.value, "EUR")}`;
}

async function renderExposure() {
  const exposure = overviewPortfolio?.exposure;
  const box = $("geo-map");
  const byContinent = geoPref.level === "continent";
  $("geo-level").value = geoPref.level;
  $("geo-col-name").textContent = byContinent ? "Continent" : "Pays";
  const source = byContinent ? exposure?.continents : exposure?.countries;
  // « Autres » n'a pas de part (hors du calcul des %) : rangé en bas au tri par part.
  const rows = (source ?? []).map((c) => ({ ...c, share: c.pct, pct: c.pct ?? "-1" }));
  // Zone d'un tracé : le pays, ou son continent (code hors liste : Autres).
  const zoneOf = (code) => (byContinent ? exposure?.continent_of?.[code] ?? "autres" : code);
  fillSortable("geo-table", rows, (row) => {
    const tr = document.createElement("tr");
    tr.dataset.code = row.code;
    tr.append(cell(row.name), cell(row.share === null ? "–" : `${formatDecimal(row.share)} %`, "num"), cell(formatDecimal(row.value, "EUR"), "num"));
    return tr;
  }, "Aucune ligne valorisée pour l'instant.");
  const missing = exposure?.missing ?? [];
  const banner = $("geo-missing");
  banner.hidden = !missing.length;
  if (missing.length) {
    const share = missing.reduce((t, m) => t + Number(m.pct ?? 0), 0);
    const names = missing.map((m) => m.asset).join(", ");
    banner.textContent = `${formatDecimal(share.toFixed(1))} % sans pays connu (${names}). Choisis ${missing.length > 1 ? "leur" : "son"} exposition dans Gérer, fiche de l'actif.`;
  }
  // Lignes à répartition devinée : leur nombre, le détail dans l'infobulle (D-091).
  const guessed = exposure?.guessed ?? [];
  const note = $("geo-note");
  note.replaceChildren();
  if (guessed.length) {
    note.append(`Répartition devinée pour ${guessed.length} ligne${guessed.length > 1 ? "s" : ""}, à préciser dans la fiche de l'actif si besoin.`);
    note.append(" ", makeTip(guessed.map((g) => `${g.asset} : ${g.why}.`).join(" ")));
  }

  let map;
  try {
    map = await loadWorldMap();
  } catch (err) {
    box.textContent = err.message;
    return;
  }
  const byCode = new Map(rows.map((r) => [r.code, r]));
  const max = Math.max(0, ...rows.filter((r) => !GEO_ZONES.has(r.code) && r.code !== "autres").map((r) => Number(r.pct)));
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${map.largeur} ${map.hauteur}`);
  svg.setAttribute("aria-hidden", "true");
  for (const [code, d] of Object.entries(map.pays)) {
    const path = document.createElementNS(SVG_NS, "path");
    path.setAttribute("d", d);
    path.dataset.code = zoneOf(code);
    const row = byCode.get(path.dataset.code);
    if (row && Number(row.pct) > 0) {
      path.classList.add("on");
      path.style.fill = geoShade(Number(row.pct), max); // CSSOM : permis par la CSP
    }
    svg.append(path);
  }
  const tip = document.createElement("div");
  tip.className = "geo-tip";
  tip.hidden = true;
  box.replaceChildren(svg, tip);
  // Infobulle au survol d'un pays exposé, et ligne du tableau mise en avant.
  const highlight = (code) => {
    for (const tr of $("geo-table").tBodies[0].rows) tr.classList.toggle("active", tr.dataset.code === code);
  };
  svg.addEventListener("pointermove", (event) => {
    const code = event.target.dataset?.code;
    const row = code && byCode.get(code);
    if (!row) { tip.hidden = true; highlight(null); return; }
    const area = box.getBoundingClientRect();
    tip.textContent = geoTipText(row);
    tip.hidden = false;
    const x = Math.min(event.clientX - area.left + 12, area.width - tip.offsetWidth - 4);
    tip.style.left = `${Math.max(4, x)}px`;
    tip.style.top = `${Math.max(4, event.clientY - area.top - tip.offsetHeight - 10)}px`;
    highlight(code);
  });
  svg.addEventListener("pointerleave", () => { tip.hidden = true; highlight(null); });
  // Survol d'une ligne du tableau : le pays ressort sur la carte.
  $("geo-table").tBodies[0].onpointerover = (event) => {
    const code = event.target.closest("tr")?.dataset.code;
    for (const p of svg.querySelectorAll("path.hot")) p.classList.remove("hot");
    if (code) for (const p of svg.querySelectorAll(`path[data-code="${CSS.escape(code)}"]`)) p.classList.add("hot");
  };
  $("geo-table").tBodies[0].onpointerleave = () => {
    for (const p of svg.querySelectorAll("path.hot")) p.classList.remove("hot");
  };
}

bindSortable("geo-table", ["pct", "value"]);
$("geo-level").addEventListener("change", (event) => {
  geoPref.level = event.target.value;
  savePref(GEO_KEY, geoPref);
  renderExposure();
});

// --- Fiche de l'actif : choix de la répartition --------------------------------------------
// Une liste : Automatique (devinée par l'app), un modèle d'indice, un seul pays ou une
// répartition personnalisée (lignes pays + %). Rien n'est saisi : la répartition devinée vaut.

const geoName = (code) => geoRef?.countries.find((c) => c.code === code)?.name ?? code;

function countryOptions(select, value) {
  select.replaceChildren(...geoRef.countries.map((c) => new Option(c.name, c.code, false, c.code === value)));
}

const partsKey = (parts) => parts.map((p) => `${p.country}:${Number(p.weight)}`).sort().join("|");

function geoRow(country = "", weight = "") {
  const row = document.createElement("div");
  row.className = "geo-row";
  const select = document.createElement("select");
  select.setAttribute("aria-label", "Pays");
  countryOptions(select, country);
  if (!country) select.prepend(new Option("Choisir un pays", "", true, true));
  const input = document.createElement("input");
  input.autocomplete = "off";
  input.inputMode = "decimal";
  input.placeholder = "%";
  input.setAttribute("aria-label", "Part en %");
  input.value = weight ? String(weight).replace(".", ",") : "";
  input.addEventListener("input", showGeoTotal);
  const del = document.createElement("button");
  del.type = "button";
  del.className = "icon";
  del.setAttribute("aria-label", "Retirer ce pays");
  const ic = document.createElementNS(SVG_NS, "svg");
  ic.setAttribute("class", "ic");
  ic.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(SVG_NS, "use");
  use.setAttribute("href", "#i-x");
  ic.append(use);
  del.append(ic);
  del.onclick = () => { row.remove(); showGeoTotal(); };
  row.append(select, input, del);
  return row;
}

function customParts() {
  return [...$("asset-geo-list").children].map((row) => ({
    country: row.querySelector("select").value,
    weight: cleanDecimal(row.querySelector("input").value),
  })).filter((p) => p.country && p.weight && Number(p.weight) > 0);
}

function showGeoTotal() {
  const total = customParts().reduce((t, p) => t + Number(p.weight), 0);
  const rest = 100 - total;
  $("asset-geo-total").textContent = `Total : ${formatDecimal(String(Math.round(total * 100) / 100))} %${rest > 0.005 ? ` ; le reste (${formatDecimal(String(Math.round(rest * 100) / 100))} %) compte en « Autres »` : ""}`;
}

function syncGeoModel() {
  const model = $("asset-geo-model").value;
  $("asset-geo-one").hidden = model !== "pays";
  $("asset-geo-rows").hidden = model !== "perso";
  const id = $("form-asset").dataset.id;
  const guess = geoRef?.assets[id]?.guess;
  const template = geoRef?.templates.find((t) => t.key === model);
  // Détail au survol de la liste : raison de la répartition devinée, ou parts du modèle.
  $("asset-geo-model").title = model === "auto"
    ? (guess ? `Devinée : ${guess.why}.` : id ? "Rien à deviner : l'actif compte en « sans pays connu »." : "L'app la devine à l'enregistrement.")
    : template ? template.parts.map((p) => `${geoName(p.country)} ${formatDecimal(p.weight)} %`).join(", ") : "";
  if (model === "perso" && !$("asset-geo-list").children.length) {
    // Point de départ : la répartition devinée, à corriger.
    for (const p of guess?.parts ?? []) $("asset-geo-list").append(geoRow(p.country, p.weight));
    if (!$("asset-geo-list").children.length) $("asset-geo-list").append(geoRow());
  }
  showGeoTotal();
}

async function openAssetGeo(assetId) {
  const select = $("asset-geo-model");
  select.disabled = true;
  try {
    geoRef = await api("/api/geo");
  } catch {
    geoRef = null;
  }
  select.disabled = !geoRef;
  openAssetSectors(assetId); // secteurs (D-159), mêmes données
  if (!geoRef) {
    select.replaceChildren(new Option("Indisponible", "auto"));
    return;
  }
  // « Automatique » montre ce que l'app a deviné : un pays, un indice ou « sans pays ».
  const guess = geoRef.assets[assetId]?.guess;
  const template = guess && geoRef.templates.find((t) => partsKey(t.parts) === partsKey(guess.parts));
  const result = !assetId ? "" : !guess ? "sans pays" : guess.parts.length === 1 ? geoName(guess.parts[0].country) : template?.label.split(",")[0] ?? "devinée";
  const options = [new Option(result ? `Auto · ${result}` : "Automatique", "auto")];
  const group = document.createElement("optgroup");
  group.label = "Indices";
  group.append(...geoRef.templates.map((t) => new Option(t.label, t.key)));
  select.replaceChildren(...options, group, new Option("Un seul pays", "pays"), new Option("Personnalisée", "perso"));
  showGeoFileResult("");
  countryOptions($("asset-geo-country"), "FR");
  $("asset-geo-list").replaceChildren();
  const saved = geoRef.assets[assetId]?.saved ?? [];
  let model = "auto";
  if (saved.length) {
    const key = partsKey(saved);
    const template = geoRef.templates.find((t) => partsKey(t.parts) === key);
    if (template) model = template.key;
    else if (saved.length === 1 && Number(saved[0].weight) === 100) {
      model = "pays";
      $("asset-geo-country").value = saved[0].country;
    } else {
      model = "perso";
      for (const p of saved) $("asset-geo-list").append(geoRow(p.country, p.weight));
    }
  }
  select.value = model;
  syncGeoModel();
}

// Corps envoyé avec la fiche : [] = devinée par l'app ; null = inchangée (liste indisponible).
function assetGeoBody() {
  if (!geoRef) return null;
  const model = $("asset-geo-model").value;
  if (model === "auto") return [];
  if (model === "pays") return [{ country: $("asset-geo-country").value, weight: "100" }];
  if (model === "perso") return customParts();
  return geoRef.templates.find((t) => t.key === model)?.parts ?? [];
}

// Fichier de positions de l'émetteur (D-158) : lu par le serveur local, parts reportées dans la
// répartition personnalisée, à vérifier puis enregistrer avec la fiche. Le fichier n'est pas gardé.
let geoBefore = null; // répartition d'avant la lecture du fichier, pour revenir en arrière

function showGeoFileResult(text, kind = "ok", keepModel = false) {
  const el = $("asset-geo-file-result");
  el.replaceChildren(text);
  el.className = `wide filter-banner fill-result ${kind}`;
  el.hidden = !text;
  if (keepModel) {
    const back = document.createElement("button");
    back.type = "button";
    back.className = "secondary";
    back.textContent = "Garder l'ancienne répartition";
    back.onclick = () => {
      $("asset-geo-list").replaceChildren(...(geoBefore?.parts ?? []).map((p) => geoRow(p.country, p.weight)));
      $("asset-geo-model").value = geoBefore?.model ?? "auto";
      showGeoFileResult("");
      syncGeoModel();
    };
    el.append(back);
  }
}

// Champs de la fiche que le fichier peut donner : nom (s'il est vide), classe ETF, devise et ISIN
// d'un nouvel actif. Renvoie la phrase qui le dit, ou "".
function fillFromFund(fund) {
  const form = $("form-asset");
  const done = [];
  if (fund.name && !form.name.value.trim()) {
    form.name.value = fund.name;
    done.push("nom");
  }
  if (!["etf", "fonds"].includes(form.asset_class.value)) {
    form.asset_class.value = "etf";
    syncAssetForm();
    done.push("classe");
  }
  // La devise de cotation donnée par Yahoo passe avant celle du fonds.
  if (!form.dataset.id && !placement?.currency && fund.currency && form.currency.value !== fund.currency) {
    form.currency.value = fund.currency;
    syncHolding();
    done.push("devise");
  }
  if (fund.isin && !form.isin.value.trim()) {
    form.isin.value = fund.isin;
    done.push("ISIN");
  }
  const hint = !fund.isin && !form.ticker.value.trim() ? "Ticker absent du fichier : saisis-le. " : "";
  return `${done.length ? `Fiche remplie d'après le fichier : ${done.join(", ")}. ` : ""}${hint}`;
}

// Ticker vide et ISIN donné par le fichier : la cotation se cherche, comme à la saisie.
function fillTickerFromIsin(fund) {
  const form = $("form-asset");
  if (!fund.isin || form.ticker.value.trim()) return;
  form.ticker.value = fund.isin;
  runAssetFill("ticker");
}

async function readGeoFile(file) {
  const pick = $("asset-geo-file-pick");
  pick.disabled = true;
  showGeoFileResult("Lecture du fichier…", "info");
  try {
    const name = encodeURIComponent($("form-asset").elements.name.value.trim());
    const res = await api(`/api/geo/composition?name=${name}`, {
      method: "POST",
      headers: { ...profileHeaders(), "Content-Type": "application/octet-stream" },
      body: file,
    });
    geoBefore = { model: $("asset-geo-model").value, parts: customParts() };
    const filled = fillFromFund(res.fund);
    if (res.substitute) {
      // ETF synthétique : le fichier décrit le panier détenu, pas l'indice. On prend le modèle
      // de l'indice quand son nom est reconnu, sinon on revient à l'ancien choix.
      const why = "ETF synthétique : son fichier décrit les titres qu'il détient, pas l'indice qu'il suit.";
      if (res.template) {
        $("asset-geo-model").value = res.template.key;
        syncGeoModel();
        showGeoFileResult(`${filled}${why} Modèle « ${res.template.label.split(",")[0]} » choisi à la place. `, "warn", true);
      } else {
        $("asset-geo-model").value = geoBefore.model;
        syncGeoModel();
        showGeoFileResult(`${filled}${why} Choisis le modèle de son indice, ou le fichier d'un ETF physique sur le même indice.`, "warn");
      }
      fillSectorsFromFile(res);
      fillTickerFromIsin(res.fund);
      return;
    }
    $("asset-geo-list").replaceChildren(...res.parts.map((p) => geoRow(p.country, p.weight)));
    $("asset-geo-model").value = "perso";
    syncGeoModel();
    const count = res.parts.filter((p) => p.country !== "ZZ").length;
    const facts = [`${count} pays`];
    if (res.as_of) facts.push(`positions du ${frDate(res.as_of)}`);
    if (Number(res.weight_ignored) > 0) facts.push(`${formatDecimal(res.weight_ignored)} % ignorés (liquidités, dérivés, pays inconnus)`);
    const sectors = fillSectorsFromFile(res);
    showGeoFileResult(`${filled}Répartition lue : ${facts.join(", ")}.${res.by_isin ? " Pays déduits des ISIN, moins précis." : ""}${sectors} Vérifie puis enregistre.`, res.by_isin || res.unknown.length ? "warn" : "ok");
    fillTickerFromIsin(res.fund);
  } catch (err) {
    showGeoFileResult(err.message, "ko");
  } finally {
    pick.disabled = false;
  }
}

$("asset-geo-model").addEventListener("change", () => {
  showGeoFileResult("");
  syncGeoModel();
});
$("asset-geo-file-pick").addEventListener("click", () => $("asset-geo-file-input").click());
$("asset-geo-file-input").addEventListener("change", (event) => {
  const file = event.target.files[0];
  event.target.value = ""; // choisir deux fois le même fichier doit marcher
  if (file) readGeoFile(file);
});
$("asset-geo-add").addEventListener("click", () => {
  $("asset-geo-list").append(geoRow());
  showGeoTotal();
});
