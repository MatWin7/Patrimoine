// --- Logos des actifs, comptes et dettes (D-173, D-193, D-194) -----------------------------------
// Devant un nom : un point de sa couleur dans les graphiques, puis son logo, sinon ses initiales.
// Les images viennent de l'app ou de la base du profil ; la page n'en demande à aucun site.

let logos = {}; // {id de l'actif: {source, src}}
let shippedLogos = { accounts: {}, debts: {}, assets: new Set() }; // livrés avec l'app
let logosOnline = false; // recherche chez Wikimedia activée (Réglages)
let logosStale = true; // à relire : ouverture de la page, logo choisi
let logosSeen = ""; // noms et codes à la dernière lecture : un changement la refait
let logoChoice = null; // choix fait dans la fiche ouverte, appliqué à l'enregistrement
const LOGO_SIZE = 128;

// Deux lettres : premiers mots qui distinguent (« ETF » ouvre la moitié des noms).
function initials(name) {
  const words = name.replace(/[^\p{L}\p{N} ]/gu, " ").split(/\s+/).filter(Boolean);
  const useful = words.length > 1 ? words.filter((w) => !/^(etf|le|la|les|de|du|des|the)$/i.test(w)) : words;
  const [a = "", b = ""] = useful.length ? useful : words;
  return (b ? a[0] + b[0] : a.slice(0, 2)).toUpperCase();
}

// Un logo noir se perd sur le thème sombre, un blanc sur le clair : la feuille de style leur met
// alors un fond. Noir : une part visible du dessin est très foncée. Blanc : il l'est presque tout.
const logoTones = new Map(); // {src: classes}, mesuré une fois par image
function logoTone(img) {
  const side = 48;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = side;
  const ctx = canvas.getContext("2d");
  ctx.drawImage(img, 0, 0, side, side);
  const { data } = ctx.getImageData(0, 0, side, side);
  const clear = (x, y) => x < 0 || y < 0 || x >= side || y >= side || data[(y * side + x) * 4 + 3] < 128;
  let [ink, white, edge, dark] = [0, 0, 0, 0];
  for (let y = 0; y < side; y += 1) {
    for (let x = 0; x < side; x += 1) {
      if (clear(x, y)) continue;
      const i = (y * side + x) * 4;
      // Clarté perçue (approchée, gamma 2,2) : un rouge vif reste lisible sur fond noir, pas un bleu nuit.
      const [r, g, b] = [data[i], data[i + 1], data[i + 2]].map((v) => (v / 255) ** 2.2);
      const light = 0.2126 * r + 0.7152 * g + 0.0722 * b;
      ink += 1;
      if (light > 0.75) white += 1;
      if (clear(x - 1, y) || clear(x + 1, y) || clear(x, y - 1) || clear(x, y + 1)) {
        edge += 1; // seul le bord touche la page : du noir au milieu d'un logo bleu reste lisible
        if (light < 0.1) dark += 1;
      }
    }
  }
  return [dark > edge * 0.2 && "tone-dark", white > ink * 0.6 && ink < side * side && "tone-light"].filter(Boolean);
}

function paintTone(el, img, src) {
  if (!logoTones.has(src)) logoTones.set(src, logoTone(img));
  if (el.contains(img)) el.classList.add(...logoTones.get(src));
}

function paintBadge(el, name, color, src) {
  el.previousElementSibling?.style.setProperty("--tint", color);
  // Initiales hors du texte de la page (attribut lu par la feuille de style) : ni le tri, ni la
  // copie, ni un lecteur d'écran ne les ajoutent au nom.
  el.dataset.initials = src ? "" : initials(name);
  el.classList.toggle("has-image", Boolean(src));
  el.classList.remove("tone-dark", "tone-light");
  const img = document.createElement("img");
  img.alt = "";
  el.replaceChildren(...(src ? [img] : []));
  if (!src) return;
  img.addEventListener("load", () => paintTone(el, img, src));
  img.src = src;
  if (logoTones.has(src)) paintTone(el, img, src);
}

function badge(kind, name, id = "") {
  const [box, dot, el] = ["badge", "dot", "logo"].map((className) => {
    const span = document.createElement("span");
    span.className = className;
    return span;
  });
  box.setAttribute("aria-hidden", "true");
  Object.assign(el.dataset, { kind, name, id });
  box.append(...(kind === "debt" ? [] : [dot]), el); // une dette n'a pas de couleur dans les graphiques
  repaintBadge(el);
  return box;
}
const assetBadge = (name) => badge("asset", name);
const accountBadge = (name) => badge("account", name);
const debtBadge = (name, id) => badge("debt", name, id); // deux dettes peuvent avoir le même nom

function repaintBadge(el) {
  const { kind, name, id } = el.dataset;
  if (kind === "debt") return paintBadge(el, name, otherColor(), shippedLogos.debts[id]);
  const item = (kind === "asset" ? lists.assets : lists.accounts).find((i) => i.name === name);
  if (kind === "asset") {
    const color = item?.color ? css(PALETTE[item.color - 1]) : partColor("ligne", name);
    return paintBadge(el, name, color, logos[item?.id]?.src);
  }
  return paintBadge(el, name, partColor("compte", name), shippedLogos.accounts[item?.id]);
}

function applyLogos(data) {
  logos = data.logos;
  logosOnline = data.online;
  $("logos-online").checked = logosOnline;
  shippedLogos = { accounts: data.accounts, debts: data.debts, assets: new Set(data.shipped) };
  for (const el of document.querySelectorAll(".logo[data-kind]")) repaintBadge(el);
}

// Lus une fois, puis seulement après un changement. Une crypto sans logo : demandé une fois à
// CoinGecko (et une action à Wikimedia, si c'est activé) ; sans réponse, les initiales restent et l'app réessaie à la prochaine ouverture.
async function refreshLogos() {
  const seen = JSON.stringify([
    lists.assets.map((a) => [a.id, a.name, a.asset_class, a.isin, a.ticker, a.coingecko_id]),
    [...lists.accounts, ...lists.debts].map((a) => [a.id, a.name, a.institution]),
  ]);
  if (!logosStale && seen === logosSeen) return;
  logosStale = false;
  logosSeen = seen;
  const data = await api("/api/logos");
  applyLogos(data);
  if (data.missing) applyLogos(await api("/api/logos/fetch", { method: "POST" }));
}

// --- Fiche de l'actif : logo choisi, appliqué seulement par « Enregistrer » ---
function showLogoChoice() {
  const form = $("form-asset");
  const saved = logos[form.dataset.id];
  const src = logoChoice ? logoChoice.src : saved?.src;
  const own = logoChoice ? logoChoice.kind === "image" : saved?.source === "image";
  const asset = lists.assets.find((a) => String(a.id) === form.dataset.id);
  const color = form.color.value ? css(PALETTE[Number(form.color.value) - 1]) : asset ? partColor("ligne", asset.name) : otherColor();
  paintBadge($("asset-logo"), form.name.value.trim() || "?", color, src);
  const coin = form.coingecko_id.value.trim() && !form.coingecko_id.closest("[hidden]");
  $("asset-logo-none").hidden = !src;
  const none = logoChoice ? logoChoice.kind === "none" : saved?.source === "aucun";
  const shipped = !coin && shippedLogos.assets.has(Number(form.dataset.id));
  const search = !coin && !shipped && logosOnline && form.asset_class.value === "action" && form.isin.value.trim();
  $("asset-logo-auto").hidden = !(coin || shipped || search) || !(own || none);
  $("asset-logo-auto").textContent = shipped ? "Logo de l'app" : coin ? "Logo CoinGecko" : "Chercher en ligne";
  $("asset-logo-note").textContent = logoChoice?.kind === "auto"
    ? (shipped ? "Remis à l'enregistrement." : `Demandé à ${coin ? "CoinGecko" : "Wikimedia"} à l'enregistrement.`)
    : src && !own ? `Logo : ${{ app: "fourni avec l'app", wikimedia: "Wikimedia" }[saved?.source] ?? "CoinGecko"}` : "";
}

function openAssetLogo() {
  logoChoice = null;
  showLogoChoice();
}

function chooseLogo(kind, extra = {}) {
  logoChoice = { kind, ...extra };
  showLogoChoice();
}

// Image réduite dans un carré transparent et réencodée : l'original et ses métadonnées (lieu de
// la prise de vue) ne quittent pas la page. Un SVG devient une image ordinaire.
async function shrinkLogo(file) {
  const url = URL.createObjectURL(file);
  try {
    const img = new Image();
    img.src = url;
    await img.decode();
    const ratio = LOGO_SIZE / Math.max(img.width, img.height);
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = LOGO_SIZE;
    const [w, h] = [img.width * ratio, img.height * ratio];
    canvas.getContext("2d").drawImage(img, (LOGO_SIZE - w) / 2, (LOGO_SIZE - h) / 2, w, h);
    return { blob: await new Promise((resolve) => canvas.toBlob(resolve, "image/png")), src: canvas.toDataURL("image/png") };
  } catch {
    throw new Error("Image illisible. Choisis un fichier PNG, JPEG, WebP ou SVG.");
  } finally {
    URL.revokeObjectURL(url);
  }
}

// Après l'enregistrement de l'actif, dont le numéro est connu seulement à ce moment.
async function saveAssetLogo(assetId) {
  const choice = logoChoice;
  logoChoice = null;
  logosStale = true;
  if (!choice) return;
  const path = `/api/assets/${assetId}/logo`;
  if (choice.kind === "image") await api(path, { method: "PUT", body: choice.blob, headers: { ...profileHeaders(), "Content-Type": "image/png" } });
  else await api(choice.kind === "auto" ? `${path}?auto=true` : path, { method: "DELETE" });
}

$("asset-logo-pick").addEventListener("click", () => $("asset-logo-input").click());
$("asset-logo-input").addEventListener("change", async (event) => {
  event.stopPropagation();
  const [file] = event.target.files;
  event.target.value = "";
  if (!file) return;
  try {
    chooseLogo("image", await shrinkLogo(file));
  } catch (err) {
    showMessage(err.message, true);
  }
});
$("asset-logo-none").addEventListener("click", () => chooseLogo("none"));
$("asset-logo-auto").addEventListener("click", () => chooseLogo("auto"));
for (const kind of ["input", "change"]) $("form-asset").addEventListener(kind, () => showLogoChoice());

// Réglages, Logos : rien ne part avant ce choix ; activé, la recherche commence tout de suite.
$("logos-online").addEventListener("change", async (event) => {
  const box = event.target;
  const state = $("logos-online-state");
  const enabled = box.checked;
  box.disabled = true;
  try {
    let data = await api("/api/logos/online", { method: "PUT", body: JSON.stringify({ enabled }) });
    applyLogos(data);
    state.textContent = "";
    if (enabled && data.missing) {
      state.textContent = "Recherche en cours…";
      data = await api("/api/logos/fetch", { method: "POST" });
      applyLogos(data);
      state.textContent = data.missing ? "Recherche incomplète, suite à la prochaine ouverture." : "Recherche terminée.";
    }
  } catch (err) {
    box.checked = logosOnline;
    state.textContent = err.message;
  } finally {
    box.disabled = false;
  }
});
