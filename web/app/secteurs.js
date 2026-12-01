// --- Exposition par secteur (D-159) --------------------------------------------------------
// Carte de l'onglet Visualisations, d'après `sectors` de /api/portfolio (suit le filtre de
// lignes, part en actions seulement), et répartition par secteur dans la fiche d'un actif
// (listes et modèles lus dans /api/geo, déjà chargé par exposition.js : `geoRef`).

function renderSectors() {
  const data = overviewPortfolio?.sectors;
  // « Autres » (part non classée) : valeur seule, hors des % (comme pour les pays).
  const rows = (data?.sectors ?? []).map((s) => ({ ...s, other: s.pct === null, pct: s.pct ?? "-1" }));
  const max = Math.max(0, ...rows.map((r) => Number(r.pct)));
  fillSortable("sector-table", rows, (row) => {
    const tr = document.createElement("tr");
    const bar = document.createElement("td");
    bar.className = "sector-bar-col";
    const track = document.createElement("span");
    track.className = "sector-bar";
    const fill = document.createElement("span");
    fill.style.width = `${max > 0 && !row.other ? (Number(row.pct) / max) * 100 : 0}%`; // CSSOM : permis par la CSP
    track.append(fill);
    if (!row.other) bar.append(track);
    const name = cell(row.name);
    if (row.other) name.append(" ", makeTip("Part non classée (secteur absent du fichier ou de la saisie) : sa valeur est montrée, mais elle ne compte pas dans les %."));
    tr.append(name, bar, cell(row.other ? "—" : `${formatDecimal(row.pct)} %`, "num"), cell(formatDecimal(row.value, "EUR"), "num"));
    return tr;
  }, "Aucune action, aucun ETF ni fonds actions valorisé pour l'instant.");
  const missing = data?.missing ?? [];
  const banner = $("sector-missing");
  banner.hidden = !missing.length;
  if (missing.length) {
    const share = missing.reduce((t, m) => t + Number(m.pct ?? 0), 0);
    const names = missing.map((m) => m.asset).join(", ");
    banner.textContent = `${formatDecimal(share.toFixed(1))} % sans secteur connu (${names}). Choisis ${missing.length > 1 ? "leurs secteurs" : "son secteur"} dans Gérer, fiche de l'actif (« Remplir » pour une action).`;
  }
  const note = $("sector-note");
  note.replaceChildren();
  if (data && Number(data.equities) + Number(data.outside) > 0) {
    note.append(`Part en actions : ${formatDecimal(data.equities, "EUR")} ; hors actions, non comptés : ${formatDecimal(data.outside, "EUR")}.`);
  }
  const guessed = data?.guessed ?? [];
  if (guessed.length) {
    note.append(` Secteurs devinés pour ${guessed.length} ligne${guessed.length > 1 ? "s" : ""}.`);
    note.append(" ", makeTip(guessed.map((g) => `${g.asset} : ${g.why}.`).join(" ")));
  }
}

bindSortable("sector-table", ["pct", "value"]);

// --- Fiche de l'actif : choix des secteurs --------------------------------------------------
// Une liste : Automatique (modèle de l'indice ou secteur du nom), un modèle d'indice, un seul
// secteur, ou une répartition personnalisée (lignes secteur + %).

const sectorName = (key) => geoRef?.sectors?.find((s) => s.code === key)?.name ?? key;
const sectorKey = (parts) => parts.map((p) => `${p.sector}:${Number(p.weight)}`).sort().join("|");
const SECTOR_ONE = "un:"; // valeur de la liste pour un seul secteur : « un:sante »

function sectorRow(sector = "", weight = "") {
  const row = geoRow("", weight); // même ligne que les pays : liste, part, bouton retirer
  const select = row.querySelector("select");
  select.setAttribute("aria-label", "Secteur");
  select.replaceChildren(...geoRef.sectors.map((s) => new Option(s.name, s.code, false, s.code === sector)));
  if (!sector) select.prepend(new Option("Choisir un secteur", "", true, true));
  const input = row.querySelector("input");
  input.removeEventListener("input", showGeoTotal);
  input.addEventListener("input", showSectorTotal);
  const del = row.querySelector("button");
  del.setAttribute("aria-label", "Retirer ce secteur");
  del.onclick = () => { row.remove(); showSectorTotal(); };
  return row;
}

function customSectors() {
  return [...$("asset-sector-list").children].map((row) => ({
    sector: row.querySelector("select").value,
    weight: cleanDecimal(row.querySelector("input").value),
  })).filter((p) => p.sector && p.weight && Number(p.weight) > 0);
}

function showSectorTotal() {
  const total = customSectors().reduce((t, p) => t + Number(p.weight), 0);
  const rest = 100 - total;
  $("asset-sector-total").textContent = `Total : ${formatDecimal(String(Math.round(total * 100) / 100))} %${rest > 0.005 ? ` ; le reste (${formatDecimal(String(Math.round(rest * 100) / 100))} %) compte en « Autres »` : ""}`;
}

function setSectorRows(parts) {
  $("asset-sector-list").replaceChildren(...parts.map((p) => sectorRow(p.sector, p.weight)));
}

function syncSectorModel() {
  const select = $("asset-sector-model");
  if (!select.value) select.value = "auto"; // remis à vide quand la classe l'a masqué
  const model = select.value;
  const field = select.closest("label");
  $("asset-sector-rows").hidden = model !== "perso" || field.hidden;
  const id = $("form-asset").dataset.id;
  const guess = geoRef?.assets[id]?.sector_guess;
  const template = geoRef?.sector_templates?.find((t) => t.key === model);
  select.title = model === "auto"
    ? (guess ? `Deviné : ${guess.why}.` : id ? "Rien à deviner : l'actif compte en « sans secteur connu »." : "L'app le devine à l'enregistrement quand elle peut.")
    : template ? template.parts.map((p) => `${sectorName(p.sector)} ${formatDecimal(p.weight)} %`).join(", ") : "";
  if (model === "perso" && !$("asset-sector-list").children.length) {
    setSectorRows(guess?.parts ?? []);
    if (!$("asset-sector-list").children.length) $("asset-sector-list").append(sectorRow());
  }
  showSectorTotal();
}

function openAssetSectors(assetId) {
  const select = $("asset-sector-model");
  $("asset-sector-list").replaceChildren();
  if (!geoRef?.sectors) {
    select.replaceChildren(new Option("Indisponible", "auto"));
    select.disabled = true;
    syncSectorModel();
    return;
  }
  select.disabled = false;
  const ref = geoRef.assets[assetId];
  const guess = ref?.sector_guess;
  const guessTemplate = guess && geoRef.sector_templates.find((t) => sectorKey(t.parts) === sectorKey(guess.parts));
  const result = !assetId ? "" : !guess ? "sans secteur" : guess.parts.length === 1 ? sectorName(guess.parts[0].sector) : guessTemplate?.label.split(",")[0] ?? "deviné";
  const indices = document.createElement("optgroup");
  indices.label = "Indices";
  indices.append(...geoRef.sector_templates.map((t) => new Option(t.label, t.key)));
  const ones = document.createElement("optgroup");
  ones.label = "Un seul secteur";
  ones.append(...geoRef.sectors.filter((s) => s.code !== "autres").map((s) => new Option(s.name, SECTOR_ONE + s.code)));
  select.replaceChildren(new Option(result ? `Auto · ${result}` : "Automatique", "auto"), indices, ones, new Option("Personnalisée", "perso"));
  const saved = ref?.sector_saved ?? [];
  let model = "auto";
  if (saved.length) {
    const template = geoRef.sector_templates.find((t) => sectorKey(t.parts) === sectorKey(saved));
    if (template) model = template.key;
    else if (saved.length === 1 && Number(saved[0].weight) === 100 && saved[0].sector !== "autres") model = SECTOR_ONE + saved[0].sector;
    else {
      model = "perso";
      setSectorRows(saved);
    }
  }
  select.value = model;
  syncSectorModel();
}

// Corps envoyé avec la fiche : [] = deviné par l'app ; null = inchangé (liste indisponible).
function assetSectorBody() {
  if (!geoRef?.sectors) return null;
  const select = $("asset-sector-model");
  if (select.closest("label").hidden) return []; // classe sans secteur (crypto, livret...)
  const model = select.value;
  if (!model || model === "auto") return [];
  if (model.startsWith(SECTOR_ONE)) return [{ sector: model.slice(SECTOR_ONE.length), weight: "100" }];
  if (model === "perso") return customSectors();
  return geoRef.sector_templates.find((t) => t.key === model)?.parts ?? [];
}

// « Remplir » d'une action : secteur donné par Yahoo, choisi seulement si rien n'est saisi.
// Renvoie le mot à ajouter au bandeau, ou "".
function fillSectorFromYahoo(sector) {
  const select = $("asset-sector-model");
  if (!sector || !geoRef?.sectors || select.disabled) return "";
  if (select.value !== "auto" && select.value !== SECTOR_ONE + sector) return "";
  select.value = SECTOR_ONE + sector;
  syncSectorModel();
  return `secteur (${sectorName(sector)})`;
}

// Fichier de l'émetteur (D-158) : secteurs lus, ou modèle de l'indice d'un ETF synthétique.
// Renvoie la phrase à ajouter au bandeau, ou "".
function fillSectorsFromFile(res) {
  if (!geoRef?.sectors) return "";
  const select = $("asset-sector-model");
  if (res.sector_template) {
    select.value = res.sector_template.key;
    syncSectorModel();
    return " Secteurs : modèle de l'indice.";
  }
  if (!res.sectors?.length) return "";
  setSectorRows(res.sectors);
  select.value = "perso";
  syncSectorModel();
  return ` ${res.sectors.filter((p) => p.sector !== "autres").length} secteurs lus.`;
}

$("asset-sector-model").addEventListener("change", syncSectorModel);
$("form-asset").asset_class.addEventListener("change", syncSectorModel);
$("asset-sector-add").addEventListener("click", () => {
  $("asset-sector-list").append(sectorRow());
  showSectorTotal();
});
