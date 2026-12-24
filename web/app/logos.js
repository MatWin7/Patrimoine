// --- Logos des actifs (D-173) -------------------------------------------------------------
// Rond devant le nom d'un actif : son logo, sinon ses initiales, cerclé de la couleur de la
// ligne dans les graphiques. Les images viennent de la base du profil, jamais d'un autre site.

let logos = {}; // {id de l'actif: {source, src}}
let logosStale = true; // à relire : ouverture de la page, actif créé ou modifié
let logoChoice = null; // choix fait dans la fiche ouverte, appliqué à l'enregistrement
const LOGO_SIZE = 128;

// Deux lettres : premiers mots qui distinguent (« ETF » ouvre la moitié des noms).
function initials(name) {
  const words = name.replace(/[^\p{L}\p{N} ]/gu, " ").split(/\s+/).filter(Boolean);
  const useful = words.length > 1 ? words.filter((w) => !/^(etf|le|la|les|de|du|des|the)$/i.test(w)) : words;
  const [a = "", b = ""] = useful.length ? useful : words;
  return (b ? a[0] + b[0] : a.slice(0, 2)).toUpperCase();
}

function paintBadge(el, name, color, src) {
  el.style.setProperty("--tint", color);
  // Initiales hors du texte de la page (attribut lu par la feuille de style) : ni le tri, ni la
  // copie, ni un lecteur d'écran ne les ajoutent au nom.
  el.dataset.initials = src ? "" : initials(name);
  el.classList.toggle("has-image", Boolean(src));
  const img = document.createElement("img");
  img.alt = "";
  if (src) img.src = src;
  el.replaceChildren(...(src ? [img] : []));
}

function assetBadge(name) {
  const el = document.createElement("span");
  el.className = "logo";
  el.setAttribute("aria-hidden", "true");
  el.dataset.asset = name;
  repaintBadge(el);
  return el;
}

function repaintBadge(el) {
  const name = el.dataset.asset;
  const asset = lists.assets.find((a) => a.name === name);
  const color = asset?.color ? css(PALETTE[asset.color - 1]) : partColor("ligne", name);
  paintBadge(el, name, color, logos[asset?.id]?.src);
}

function applyLogos(data) {
  logos = data.logos;
  for (const el of document.querySelectorAll(".logo[data-asset]")) repaintBadge(el);
}

// Lus une fois, puis seulement après un changement. Une crypto sans logo : demandé une fois à
// CoinGecko ; sans réponse, les initiales restent et l'app réessaie à la prochaine ouverture.
async function refreshLogos() {
  if (!logosStale) return;
  logosStale = false;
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
  $("asset-logo-auto").hidden = !coin || !(own || none);
  $("asset-logo-note").textContent = logoChoice?.kind === "auto" ? "Demandé à CoinGecko à l'enregistrement."
    : src && !own ? "Logo : CoinGecko" : "";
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
  logosStale = true; // id CoinGecko peut-être ajouté ou corrigé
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
