// --- Repères d'un actif et remplissage sans clic (D-172) ----------------------------------
// Dès qu'un ticker, un ISIN ou un id CoinGecko est saisi pour un nouvel actif, la fiche se
// complète. Un champ que tu as rempli n'est jamais remplacé. Seul l'identifiant part.

let fillRun = 0; // une réponse arrivée après une autre saisie ou une autre fiche est ignorée
let fillBusy = ""; // recherche en cours, pour ne pas la lancer deux fois (saisie puis « Réessayer »)
let typedFields = new Set(); // champs remplis à la main depuis l'ouverture de la fiche
let coinKnown = ""; // id CoinGecko sûr : celui de l'ouverture, ou trouvé depuis
let coinUnchecked = ""; // saisi alors que CoinGecko ne répond pas
let lastFill = "ticker"; // ce que « Réessayer » relance
let fillPending = null; // recherche en cours, attendue avant d'enregistrer
let autoFields = {}; // valeurs mises par l'app : remplaçables par la recherche suivante

const RHYTHM_NAMES = { mensuel: "Mensuel", trimestriel: "Trimestriel", semestriel: "Semestriel", annuel: "Annuel" };
const compactEuros = new Intl.NumberFormat("fr-FR", { style: "currency", currency: "EUR", notation: "compact", maximumFractionDigits: 1 });
const compactNumber = new Intl.NumberFormat("fr-FR", { notation: "compact", maximumFractionDigits: 1 });

// Champ libre pour l'app : vide, ou rempli par elle et pas retouché depuis.
function canFill(name) {
  const value = $("form-asset")[name].value.trim();
  return !typedFields.has(name) && (!value || value === autoFields[name]);
}

function autoFill(name, value) {
  $("form-asset")[name].value = value;
  autoFields[name] = value;
  showLogoChoice(); // initiales du nom trouvé
}

function showAssetFacts(tiles) {
  $("asset-facts").replaceChildren(...tiles);
  $("asset-facts-box").hidden = !tiles.length;
}

function quoteFacts(f) {
  if (!f) return [];
  const perShare = (v) => formatDecimal(roundDecimal(v), f.currency);
  const tiles = [];
  if (f.last) {
    const last = `${perShare(f.last.amount)} le ${frDate(f.last.date)}`;
    const rhythm = f.yearly === null ? "Arrêté" : RHYTHM_NAMES[f.rhythm] ?? "Non établi";
    tiles.push(kpi("Dividende", rhythm, `dernier : ${last}`));
    if (f.yearly !== null) tiles.push(kpi("Rendement brut", pctText(f.yield_pct), `${perShare(f.yearly)} par action et par an`));
  } else {
    tiles.push(kpi("Dividende", "Aucun", "rien de publié depuis deux ans"));
  }
  if (f.low && f.high) {
    tiles.push(kpi("Plus haut sur un an", perShare(f.high), `plus bas : ${perShare(f.low)}`));
  }
  return tiles;
}

function coinFacts(c) {
  const tiles = [];
  if (c.market_cap) tiles.push(kpi("Capitalisation", compactEuros.format(c.market_cap), c.rank ? `n° ${c.rank} des cryptos` : ""));
  if (c.ath) {
    const since = c.from_ath_pct === null ? "" : `${formatPct(c.from_ath_pct)} depuis`;
    tiles.push(kpi("Record", formatDecimal(roundDecimal(c.ath), "EUR"), [c.ath_date && `le ${frDate(c.ath_date)}`, since].filter(Boolean).join(", ")));
  }
  if (c.circulating) {
    tiles.push(kpi("Jetons en circulation", compactNumber.format(c.circulating), c.max_supply ? `${compactNumber.format(c.max_supply)} au maximum` : "sans maximum connu"));
  }
  return tiles;
}

// Ouverture d'une fiche : repères d'un actif déjà suivi, lus sur cet ordinateur (chez
// CoinGecko pour une crypto). Sans réponse, la fiche s'ouvre sans eux.
async function openAssetFacts(asset) {
  const run = ++fillRun;
  fillBusy = "";
  typedFields = new Set();
  autoFields = {};
  coinKnown = $("form-asset").coingecko_id.value.trim();
  coinUnchecked = "";
  showAssetFacts([]);
  if (!asset) return;
  try {
    const tiles = asset.coingecko_id
      ? coinFacts((await api(`/api/coins/info?${new URLSearchParams({ q: asset.coingecko_id, search: "false" })}`)).coin ?? {})
      : quoteFacts(await api(`/api/assets/${asset.id}/facts`));
    if (run === fillRun) showAssetFacts(tiles);
  } catch {
    // Hors ligne ou source muette : rien à montrer, la fiche reste utilisable.
  }
}

async function fillFromCoin(text, run) {
  const form = $("form-asset");
  const data = await api(`/api/coins/info?${new URLSearchParams({ q: text })}`);
  if (run !== fillRun) return;
  if (data.coin) {
    form.coingecko_id.value = coinKnown = data.coin.id;
    if (data.coin.name && canFill("name")) autoFill("name", data.coin.name);
    showAssetFacts(coinFacts(data.coin));
    const quote = await loadQuote(run);
    if (run !== fillRun) return;
    const name = data.coin.name ?? data.coin.id;
    if (!quote) showFillResult(`${name} : cours introuvable pour l'instant.`, "warn", true);
    else showFillResult(placement ? "" : `${name}, cours trouvé : ${quoteText(quote.price, quote.currency)}.`, "ok");
    return;
  }
  if (!data.choices.length) {
    showFillResult("Aucune crypto trouvée chez CoinGecko. Vérifie l'id sur coingecko.com.", "ko");
    return;
  }
  showFillResult("Choisis la crypto que tu suis (plusieurs peuvent porter le même symbole).", "info");
  $("asset-ticker-choices").replaceChildren(...data.choices.map((c) => zoomChip(
    `${c.name} · ${c.symbol}`, false, () => {
      form.coingecko_id.value = c.id;
      runAssetFill("coin");
    },
  )));
  $("asset-ticker-choices").hidden = false;
}

function runAssetFill(source) {
  const form = $("form-asset");
  lastFill = source;
  const value = (source === "coin" ? form.coingecko_id : form.ticker).value.trim();
  const key = `${source} ${value.toUpperCase()}`;
  if (fillBusy === key) return fillPending;
  return (fillPending = searchAsset(source, value, key));
}

// Vrai si la source a répondu, même « introuvable » ; faux sans réseau.
async function searchAsset(source, value, key) {
  const run = ++fillRun;
  $("asset-ticker-choices").hidden = true;
  showAssetFacts([]);
  if (!value) {
    fillBusy = "";
    showFillResult("", "info");
    return true;
  }
  fillBusy = key;
  // À l'ajout, « Recherche du cours… » s'affiche sous la quantité.
  showFillResult(placement ? "" : "Recherche…", "info");
  try {
    if (source === "coin") await fillFromCoin(value, run);
    else await fillFromYahoo(value.toUpperCase(), run);
    return true;
  } catch (err) {
    if (run === fillRun) {
      showFillResult(frenchError(err.message), "ko", true);
      // Devise inconnue : à écrire, plutôt que des euros supposés.
      if (placement && source === "ticker" && !typedFields.has("currency")) {
        $("form-asset").currency.value = "";
        $("asset-more").open = true;
      }
      setPlacementPrice(null, null);
    }
    return false;
  } finally {
    if (run === fillRun) fillBusy = "";
  }
}

$("asset-retry").addEventListener("click", () => runAssetFill(lastFill));

// Un nom ou un symbole n'est pas un id CoinGecko : trouvé avant d'enregistrer, sinon « ETH »
// serait gardé tel quel, sans cours (D-195). Sans réponse de CoinGecko, enregistré comme saisi.
$("dlg-asset").addEventListener("submit", async (event) => {
  const form = $("form-asset");
  const typed = () => form.coingecko_id.value.trim();
  if (event.target !== form || form.asset_class.value !== "crypto" || !typed() || [coinKnown, coinUnchecked].includes(typed())) return;
  event.preventDefault();
  event.stopPropagation();
  if (!await runAssetFill("coin")) coinUnchecked = typed();
  if ($("dlg-asset").open && [coinKnown, coinUnchecked].includes(typed())) form.requestSubmit();
}, true); // avant l'enregistrement

$("form-asset").addEventListener("change", (event) => {
  const form = $("form-asset");
  const { name } = event.target;
  if (form.dataset.id) {
    // Actif existant : un nouveau ticker montre son cours, sans rien changer d'autre à la fiche.
    for (const kept of ["name", "asset_class", "currency"]) typedFields.add(kept);
  }
  if (name === "coingecko_id") runAssetFill("coin");
  else if (name === "ticker" && form.asset_class.value !== "crypto") runAssetFill("ticker");
  else if (name === "currency" && form.coingecko_id.value.trim() && placement?.picked) loadQuote(++fillRun);
});
// `input` et `change` ne partent que d'un geste, jamais d'une valeur mise par l'app.
for (const kind of ["input", "change"]) {
  $("form-asset").addEventListener(kind, (event) => {
    if (event.target.name) typedFields.add(event.target.name);
  });
}

// --- Dividendes des 12 prochains mois, estimés (D-172) ------------------------------------
function renderForecast(forecast) {
  $("card-forecast").hidden = !forecast.lines.length;
  $("forecast-total").textContent = `≈ ${formatDecimal(forecast.total, "EUR")} bruts, soit ${euros.format(Number(forecast.total) / 12)} par mois`;
  fillSortable("forecast-table", forecast.lines, (l) => rowOf(
    assetCell(l.asset),
    cell(l.split_pending ? "Division à régler dans Gérer" : RHYTHM_NAMES[l.rhythm] ?? "Non établi", l.split_pending ? "warn" : ""),
    cell(`vers le ${frDate(l.next_date)}`),
    cell(formatDecimal(roundDecimal(l.yearly), l.currency), "num"),
    cell(formatDecimal(l.amount, "EUR"), "num"),
    cell(pctText(l.yield_pct), "num"),
  ), "Aucun dividende attendu.");
}
bindSortable("forecast-table", ["yearly", "amount", "yield_pct"]);
