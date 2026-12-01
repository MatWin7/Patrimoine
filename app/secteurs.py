"""Exposition par secteur (D-159) : dans quels secteurs d'activité la part en actions est investie.

Fonctions pures. Une répartition est un dict {clé de secteur: part en %}. Secteurs : les onze de
la classification GICS (MSCI, S&P), en français, plus « autres » (part non classée). La part
qui manque pour atteindre 100 % va dans « autres ».

Seules les actions, les ETF et les fonds comptent : obligations, espèces, immobilier, fonds
euros, or et crypto n'ont pas de secteur et sont totalisés à part (« Hors actions »). Un ETF ou
un fonds obligataire (reconnu à son nom) aussi.

D'où vient la répartition d'un actif, dans l'ordre :
1. celle enregistrée dans sa fiche (table asset_sector) : saisie, lue dans le fichier de
   l'émetteur, ou secteur d'une action donné par Yahoo (« Remplir ») ;
2. sinon, pour un ETF ou un fonds, le modèle de l'indice reconnu dans son nom (mêmes clés
   que les modèles de pays, app/geo.py) ;
3. sinon « Non renseigné ».
"""

import re
import unicodedata
from collections.abc import Iterable
from decimal import Decimal

from app import geo
from app.models import Asset

ZERO = Decimal(0)
CENT = Decimal(100)
AUTRES = "autres"

# Ordre d'affichage : celui de la classification GICS.
NOMS = {
    "energie": "Énergie",
    "materiaux": "Matériaux",
    "industrie": "Industrie",
    "conso-cyclique": "Consommation discrétionnaire",
    "conso-base": "Consommation de base",
    "sante": "Santé",
    "finance": "Finance",
    "technologie": "Technologie",
    "communication": "Communication",
    "services-publics": "Services aux collectivités",
    "immobilier": "Immobilier",
    AUTRES: "Autres",
}


def nom(cle: str) -> str:
    return NOMS.get(cle, cle)


def cles_valides() -> frozenset[str]:
    return frozenset(NOMS)


def _sans_accents(texte: str) -> str:
    decomposed = unicodedata.normalize("NFKD", texte.lower())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9&]+", " ", plain).split())


# Libellé d'un secteur dans un fichier d'émetteur (GICS en anglais ou en français, ICB de
# STOXX) ou chez Yahoo (classification Morningstar) -> clé. Le premier motif trouvé l'emporte :
# « consommation de base » avant « consommation », « services aux collectivités » avant tout.
_MOTIFS = [
    (r"\b(utilit\w*|collectivites|services publics|electricite)\b", "services-publics"),
    (r"\b(real estate|immobili\w*|reit\w*)\b", "immobilier"),
    (r"\b(staples|defensive|consommation de base|non cyclique\w*|food)\b", "conso-base"),
    (r"\b(alimentation)\b", "conso-base"),
    (r"\b(personal care drug|grocery)\b", "conso-base"),
    (
        r"\b(discretionary|discretionnaire|cyclical|cyclique|consumer products|automobiles?"
        r"|retail|luxe|luxury|consumer services)\b",
        "conso-cyclique",
    ),
    (r"\b(communication\w*|telecom\w*|media\w*)\b", "communication"),
    (r"\b(health\w*|sante|pharma\w*|soins)\b", "sante"),
    (r"\b(financ\w*|banks?|banques?|insurance|assurances?)\b", "finance"),
    (r"\b(information technology|technolog\w*|tech)\b", "technologie"),
    (r"\b(energ\w*|oil|petrole)\b", "energie"),
    (r"\b(materials?|materiaux|chemicals?|chimie)\b", "materiaux"),
    (r"\b(basic resources|ressources de base)\b", "materiaux"),
    (r"\b(industri\w*|construction)\b", "industrie"),
]
_MOTIFS_RE = [(re.compile(motif), cle) for motif, cle in _MOTIFS]


def secteur(libelle: str) -> str | None:
    """Clé du secteur d'un libellé (« Information Technology », « Santé », « Banks »...) ;
    None si rien n'est reconnu."""
    texte = _sans_accents(libelle)
    if not texte:
        return None
    if texte == "it":
        return "technologie"
    for motif, cle in _MOTIFS_RE:
        if motif.search(texte):
            return cle
    return None


def _d(parts: dict[str, str]) -> dict[str, Decimal]:
    return {cle: Decimal(value) for cle, value in parts.items()}


# fmt: off
# Modèles des grands indices, parts en %, mêmes clés que geo.MODELES. Sources (D-159), relevées
# le 01/12/2026 :
# - fichiers des positions SPDR au 30/11/2026, colonne « Sector Classification » (GICS) :
#   MSCI World (SPPW), MSCI ACWI (SPYY), MSCI Emerging Markets (SPYM), S&P 500 (SPYL),
#   MSCI Europe (ERO, pris aussi pour le Stoxx Europe 600), MSCI Japan (ZPDJ) ;
# - Euro Stoxx 50 : fiche STOXX au 30/10/2026, dix premiers « supersecteurs » ICB ramenés aux
#   secteurs GICS (banques et assurance : Finance ; produits et services de consommation :
#   Consommation discrétionnaire ; chimie : Matériaux) ; le reste (10,2 %) en « Autres ».
# Pas de modèle pour le Nasdaq 100, le CAC 40, le DAX, la Chine et l'Inde (aucune source
# ouverte) : leur fichier d'émetteur, ou une saisie. À revoir une fois par an.
MODELES: dict[str, dict[str, Decimal]] = {
    "msci-world": _d({
        "technologie": "27.78", "finance": "16.51", "industrie": "10.92", "sante": "10.43",
        "conso-cyclique": "9.34", "communication": "7.75", "conso-base": "5.61",
        "energie": "4.22", "materiaux": "3.18", "services-publics": "2.6", "immobilier": "1.65",
    }),
    "msci-acwi": _d({
        "technologie": "29.09", "finance": "17.06", "industrie": "10.35", "sante": "9.63",
        "conso-cyclique": "9.25", "communication": "7.54", "conso-base": "5.31",
        "energie": "4.13", "materiaux": "3.49", "services-publics": "2.58", "immobilier": "1.56",
    }),
    "msci-em": _d({
        "technologie": "39.21", "finance": "21.76", "conso-cyclique": "8.08", "industrie": "6.2",
        "communication": "6.04", "materiaux": "5.77", "energie": "3.63", "sante": "3.1",
        "conso-base": "3.09", "services-publics": "2.06", "immobilier": "1.06",
    }),
    "sp-500": _d({
        "technologie": "34.94", "finance": "12.64", "sante": "10.48", "conso-cyclique": "9.79",
        "communication": "9.2", "industrie": "8.38", "conso-base": "5.24", "energie": "3.55",
        "services-publics": "2.15", "immobilier": "1.87", "materiaux": "1.76",
    }),
    "stoxx-600": _d({
        "finance": "24.53", "industrie": "17.82", "sante": "14.53", "conso-base": "9.39",
        "technologie": "7.84", "conso-cyclique": "6.15", "energie": "5.45", "materiaux": "5.35",
        "services-publics": "5.16", "communication": "3.24", "immobilier": "0.54",
    }),
    "euro-stoxx-50": _d({
        "finance": "24.4", "technologie": "17.2", "industrie": "15.5", "energie": "8.1",
        "conso-cyclique": "6.3", "services-publics": "5.9", "sante": "5.7", "materiaux": "3.7",
        "communication": "3", "autres": "10.2",
    }),
    "japon": _d({
        "industrie": "24.17", "finance": "19.3", "conso-cyclique": "16.68",
        "technologie": "15.87", "sante": "6.33", "communication": "6.19", "conso-base": "3.83",
        "materiaux": "3.71", "immobilier": "1.98", "services-publics": "1.03", "energie": "0.9",
    }),
}
# fmt: on

# Classes sans secteur : totalisées en « Hors actions ».
CLASSES_ACTIONS = frozenset({"action", "etf", "fonds"})
# ETF ou fonds obligataire, monétaire ou sur matières premières, reconnu à son nom.
HORS_ACTIONS = re.compile(
    r"\b(bonds?|obligat\w*|aggregate|treasury|govt|government|tresor|corporate|credit|"
    r"monetaire|money market|overnight|ester|gold|or physique|commodit\w*|matieres premieres)\b"
)


def en_actions(asset: Asset) -> bool:
    """L'actif compte-t-il dans l'exposition par secteur ?"""
    if asset.asset_class not in CLASSES_ACTIONS:
        return False
    return asset.asset_class == "action" or not HORS_ACTIONS.search(_sans_accents(asset.name))


def devine(asset: Asset) -> tuple[str, dict[str, Decimal]] | None:
    """Répartition devinée sans réseau, avec sa raison en quelques mots ; None si rien.
    ETF ou fonds : un secteur dans le nom (« MSCI World Health Care ») l'emporte sur le modèle
    de l'indice (« MSCI World »)."""
    if asset.asset_class in ("etf", "fonds") and en_actions(asset):
        un = secteur(asset.name)
        if un:
            return "secteur du nom", {un: CENT}
        cle = geo.modele_du_nom(asset.name)
        if cle in MODELES:
            return f"indice {geo.MODELES[cle][0]}", dict(MODELES[cle])
    return None


def complete(parts: dict[str, Decimal]) -> dict[str, Decimal]:
    """Parts ramenées à 100 % : le manque va dans « autres », un total au-dessus est réduit."""
    total = sum(parts.values(), ZERO)
    if total <= 0:
        return {}
    if total > CENT:
        return {cle: value * CENT / total for cle, value in parts.items()}
    out = {cle: value for cle, value in parts.items() if value > 0}
    if total < CENT:
        out[AUTRES] = out.get(AUTRES, ZERO) + CENT - total
    return out


def exposition(
    lignes: Iterable[tuple[Asset | None, Decimal | None]],
    saisies: dict[int, dict[str, Decimal]],
) -> dict:
    """Valeur en EUR par secteur, sur la part en actions.

    `lignes` : (actif, valeur en EUR) ; actif None = espèces. Valeurs nulles, négatives ou
    inconnues laissées de côté, comme pour les pays.
    Renvoie {"secteurs": {clé: valeur}, "manquants": {nom d'actif: valeur},
    "devines": {nom d'actif: raison}, "actions": valeur de la part en actions,
    "hors_actions": valeur du reste}.
    """
    secteurs: dict[str, Decimal] = {}
    manquants: dict[str, Decimal] = {}
    devines: dict[str, str] = {}
    actions = hors = ZERO
    for asset, valeur in lignes:
        if valeur is None or valeur <= 0:
            continue
        if asset is None or not en_actions(asset):
            hors += valeur
            continue
        actions += valeur
        if saisies.get(asset.id):
            parts = complete(saisies[asset.id])
        else:
            guess = devine(asset)
            if guess is None:
                manquants[asset.name] = manquants.get(asset.name, ZERO) + valeur
                continue
            devines[asset.name] = guess[0]
            parts = complete(guess[1])
        for cle, part in parts.items():
            secteurs[cle] = secteurs.get(cle, ZERO) + valeur * part / CENT
    return {
        "secteurs": secteurs,
        "manquants": manquants,
        "devines": devines,
        "actions": actions,
        "hors_actions": hors,
    }
