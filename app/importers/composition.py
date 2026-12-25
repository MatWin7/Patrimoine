"""Composition d'un ETF lue dans le fichier de son émetteur, fonctions pures (D-158).

L'utilisateur télécharge lui-même le fichier « Positions » / « Holdings » / « Composition » sur
le site de l'émetteur (iShares, Amundi, Xtrackers, SPDR, Vanguard…) et le dépose dans l'app :
rien ne sort de la machine, le fichier n'est pas gardé, seule la répartition par pays l'est.

Formats lus sans dépendance : CSV (via `csv_generique`), .xlsx (archive zip de XML) et le
« .xls » d'iShares, qui est en fait un classeur Excel 2003 écrit en XML (SpreadsheetML).
Un vrai .xls binaire est refusé avec un conseil (l'enregistrer en .xlsx ou CSV).

Lecture : ligne d'en-tête repérée par une colonne de poids et une colonne de pays (ou d'ISIN),
poids additionnés par pays, liquidités et dérivés ignorés, total remis à 100 %.
"""

import csv
import io
import pyexpat
import re
import zipfile
import zlib
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation
from functools import lru_cache
from xml.etree import ElementTree

from app import secteurs
from app.importers.csv_generique import CsvError, _plain, decode, read_rows

MAX_FILE_BYTES = 10 * 1024 * 1024  # un fichier de positions fait rarement plus de 3 Mo
MAX_UNZIPPED_BYTES = 60 * 1024 * 1024  # garde contre une « bombe zip »
READ_CHUNK = 256 * 1024  # décompression par morceaux : la mémoire suit la taille réelle
MAX_ELEMENTS = 1_000_000  # balises d'un fichier XML ; 9 000 lignes de 20 colonnes : 370 000
MAX_ATTRIBUTES = 4_000_000  # trois au plus par cellule dans un vrai classeur
MAX_TAG_BYTES = 1024 * 1024  # une balise, attributs compris
MAX_COLUMNS = 1000
MAX_CELL = 500  # caractères gardés par cellule : un nom de fonds ou de pays est bien plus court
MAX_ROWS = 20_000  # MSCI ACWI IMI : environ 9 000 lignes
HEADER_SCAN = 40  # l'en-tête est cherché dans les premières lignes
HUNDRED = Decimal(100)
ISIN_RE = r"[A-Z]{2}[A-Z0-9]{9}\d"
CENT = Decimal("0.01")
_TOO_BIG = "Fichier refusé : il est bien trop gros une fois décompressé."


class CompositionError(ValueError):
    """Fichier inutilisable dans son ensemble ; le message s'affiche tel quel."""


# --- Pays -------------------------------------------------------------------------------

# Code ISO 3166-1 alpha-2 -> nom français, puis autres noms rencontrés dans les fichiers
# (anglais d'iShares, SPDR, Xtrackers ; français d'Amundi et des sites FR d'iShares).
COUNTRIES: dict[str, tuple[str, ...]] = {
    "US": ("États-Unis", "United States", "USA", "United States of America", "Etats Unis"),
    "CA": ("Canada",),
    "MX": ("Mexique", "Mexico"),
    "BR": ("Brésil", "Brazil"),
    "AR": ("Argentine", "Argentina"),
    "CL": ("Chili", "Chile"),
    "CO": ("Colombie", "Colombia"),
    "PE": ("Pérou", "Peru"),
    "FR": ("France",),
    "DE": ("Allemagne", "Germany"),
    "GB": ("Royaume-Uni", "United Kingdom", "UK", "Great Britain", "England"),
    "IE": ("Irlande", "Ireland"),
    "NL": ("Pays-Bas", "Netherlands", "Holland"),
    "BE": ("Belgique", "Belgium"),
    "LU": ("Luxembourg",),
    "CH": ("Suisse", "Switzerland"),
    "AT": ("Autriche", "Austria"),
    "IT": ("Italie", "Italy"),
    "ES": ("Espagne", "Spain"),
    "PT": ("Portugal",),
    "GR": ("Grèce", "Greece"),
    "SE": ("Suède", "Sweden"),
    "NO": ("Norvège", "Norway"),
    "DK": ("Danemark", "Denmark"),
    "FI": ("Finlande", "Finland"),
    "IS": ("Islande", "Iceland"),
    "PL": ("Pologne", "Poland"),
    "CZ": ("Tchéquie", "Czech Republic", "Czechia", "République tchèque"),
    "HU": ("Hongrie", "Hungary"),
    "RO": ("Roumanie", "Romania"),
    "SK": ("Slovaquie", "Slovakia"),
    "SI": ("Slovénie", "Slovenia"),
    "HR": ("Croatie", "Croatia"),
    "EE": ("Estonie", "Estonia"),
    "LV": ("Lettonie", "Latvia"),
    "LT": ("Lituanie", "Lithuania"),
    "MT": ("Malte", "Malta"),
    "CY": ("Chypre", "Cyprus"),
    "JE": ("Jersey",),
    "GG": ("Guernesey", "Guernsey"),
    "IM": ("Île de Man", "Isle of Man"),
    "BM": ("Bermudes", "Bermuda"),
    "KY": ("Îles Caïmans", "Cayman Islands"),
    "PA": ("Panama",),
    "PR": ("Porto Rico", "Puerto Rico"),
    "RU": ("Russie", "Russia", "Russian Federation"),
    "TR": ("Turquie", "Turkey", "Türkiye"),
    "IL": ("Israël", "Israel"),
    "SA": ("Arabie saoudite", "Saudi Arabia"),
    "AE": ("Émirats arabes unis", "United Arab Emirates", "UAE"),
    "QA": ("Qatar",),
    "KW": ("Koweït", "Kuwait"),
    "BH": ("Bahreïn", "Bahrain"),
    "OM": ("Oman",),
    "EG": ("Égypte", "Egypt"),
    "MA": ("Maroc", "Morocco"),
    "ZA": ("Afrique du Sud", "South Africa"),
    "NG": ("Nigeria",),
    "KE": ("Kenya",),
    "CN": ("Chine", "China"),
    "HK": ("Hong Kong", "Hong Kong SAR", "Hong-Kong"),
    "MO": ("Macao", "Macau"),
    "TW": ("Taïwan", "Taiwan", "Taiwan (Republic of China)"),
    "JP": ("Japon", "Japan"),
    "KR": ("Corée du Sud", "Korea (South)", "South Korea", "Korea", "Republic of Korea", "Corée"),
    "IN": ("Inde", "India"),
    "ID": ("Indonésie", "Indonesia"),
    "MY": ("Malaisie", "Malaysia"),
    "TH": ("Thaïlande", "Thailand"),
    "PH": ("Philippines",),
    "VN": ("Viêt Nam", "Vietnam", "Viet Nam"),
    "SG": ("Singapour", "Singapore"),
    "PK": ("Pakistan",),
    "KZ": ("Kazakhstan",),
    "AU": ("Australie", "Australia"),
    "NZ": ("Nouvelle-Zélande", "New Zealand"),
}

_COUNTRY_BY_NAME: dict[str, str] = {
    _plain(name): code for code, names in COUNTRIES.items() for name in names
}


def country_code(text: str) -> str | None:
    """« United States », « Corée du Sud », « US » -> code ISO ; inconnu ou vide -> None."""
    plain = _plain(text)
    if not plain:
        return None
    if plain in _COUNTRY_BY_NAME:
        return _COUNTRY_BY_NAME[plain]
    upper = text.strip().upper()
    if len(upper) == 2 and upper in COUNTRIES:
        return upper
    return None


# --- En-têtes ----------------------------------------------------------------------------

# Mots des en-têtes (texte simplifié par _plain), du plus sûr au moins sûr.
WEIGHT_WORDS = [
    "weight",
    "ponderation",
    "poids",
    "percent of fund",
    "of net assets",
    "de l actif net",
    "weighting",
    "du fonds",
    "of fund",
    "allocation",
]
# Pays du risque d'abord (iShares « Location » = pays de risque), pays de cotation en dernier.
COUNTRY_WORDS = [
    "country of risk",
    "pays de risque",
    "location",
    "localisation",
    "lieu",
    "zone geographique",
    "country",
    "pays",
    "domicile",
    "trade country name",
]
ISIN_WORDS = ["isin", "code isin"]
NAME_WORDS = ["name", "nom", "libelle", "security name", "description", "titre"]
CLASS_WORDS = [
    "asset class",
    "categorie d actifs",
    "classe d actifs",
    "classe d actif",
    "type of security",
    "security type",
    "asset type",
    "type de titre",
    "type d instrument",
]
# Secteur de chaque titre (D-159) : GICS chez SPDR (« Sector Classification »), iShares et Amundi
# (« Secteur »).
SECTOR_WORDS = [
    "sector classification",
    "gics sector",
    "secteur gics",
    "sector",
    "secteur",
    "secteur d activite",
]

# Lignes qui ne sont pas des titres (classe d'actif ou pays lus) : ignorées puis total remis
# à 100 %.
NOT_A_STOCK = re.compile(
    r"\b(cash|money market|fx|forward|future|futures|derivative|derivatives|swap|option|"
    r"options|liquidite|liquidites|especes|devise|devises|contrat a terme|monetaire|"
    r"collateral|margin|currency)\b"
)


def _find_column(names: list[str], words: list[str], used: set[int]) -> int | None:
    for exact in (True, False):
        for word in words:
            for i, name in enumerate(names):
                if i in used or not name:
                    continue
                if name == word if exact else re.search(rf"\b{word}\b", name):
                    return i
    return None


@dataclass(frozen=True)
class Columns:
    header_row: int
    weight: int
    country: int | None
    isin: int | None
    asset_class: int | None
    name: int | None = None
    sector: int | None = None


def find_columns(rows: list[list[str]]) -> Columns:
    """Première ligne qui a une colonne de poids et une colonne de pays ou d'ISIN."""
    for number, row in enumerate(rows[:HEADER_SCAN]):
        names = [_plain(cell) for cell in row]
        used: set[int] = set()
        weight = _find_column(names, WEIGHT_WORDS, used)
        if weight is None:
            continue
        used.add(weight)
        country = _find_column(names, COUNTRY_WORDS, used)
        if country is not None:
            used.add(country)
        isin = _find_column(names, ISIN_WORDS, used)
        if isin is not None:
            used.add(isin)
        if country is None and isin is None:
            continue
        asset_class = _find_column(names, CLASS_WORDS, used)
        if asset_class is not None:
            used.add(asset_class)
        name = _find_column(names, NAME_WORDS, used)
        if name is not None:
            used.add(name)
        sector = _find_column(names, SECTOR_WORDS, used)
        return Columns(number, weight, country, isin, asset_class, name, sector)
    raise CompositionError(
        "Colonnes introuvables : il faut une colonne de poids (« Weight », « Pondération », "
        "« Poids »…) et une colonne de pays (« Location », « Country », « Pays »…) ou d'ISIN. "
        "Vérifie que c'est bien le fichier des positions de l'ETF."
    )


# --- Nombres et dates --------------------------------------------------------------------


def parse_weight(text: str) -> Decimal | None:
    """« 4,85 % », « 4.853217 », « 0.0485 », « 1,234.5 » -> Decimal ; vide ou « - » -> None."""
    cleaned = re.sub(r"[\s  %']", "", text.strip())
    if not cleaned or cleaned in {"-", "--", "n/a", "N/A"}:
        return None
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    else:
        cleaned = cleaned.replace(",", ".")
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not value.is_finite() or abs(value) > Decimal("1e6"):
        return None
    return value


_MONTHS = {
    "jan": 1, "janv": 1, "janvier": 1, "january": 1,
    "feb": 2, "fev": 2, "fevr": 2, "fevrier": 2, "february": 2,
    "mar": 3, "mars": 3, "march": 3,
    "apr": 4, "avr": 4, "avril": 4, "april": 4,
    "may": 5, "mai": 5,
    "jun": 6, "juin": 6, "june": 6,
    "jul": 7, "juil": 7, "juillet": 7, "july": 7,
    "aug": 8, "aou": 8, "aout": 8, "august": 8,
    "sep": 9, "sept": 9, "septembre": 9, "september": 9,
    "oct": 10, "octobre": 10, "october": 10,
    "nov": 11, "novembre": 11, "november": 11,
    "dec": 12, "decembre": 12, "december": 12,
}  # fmt: skip


def _valid(year: int, month: int, day: int) -> date | None:
    try:
        found = date(year, month, day)
    except ValueError:
        return None
    return found if found.year >= 2000 else None


def find_date(text: str) -> date | None:
    """Première date lisible dans un texte : « Nov 28, 2025 », « 28/11/2025 », « 2025-11-28 »,
    « 28 nov. 2025 »… ; aucune -> None."""
    if m := re.search(r"\b(20\d\d)-(\d\d)-(\d\d)\b", text):
        return _valid(int(m[1]), int(m[2]), int(m[3]))
    if m := re.search(r"\b(\d{1,2})[/.](\d{1,2})[/.](20\d\d)\b", text):
        return _valid(int(m[3]), int(m[2]), int(m[1]))
    plain = _plain(text)
    if m := re.search(r"\b([a-z]+) (\d{1,2}) (20\d\d)\b", plain):  # Nov 28, 2025
        if m[1] in _MONTHS:
            return _valid(int(m[3]), _MONTHS[m[1]], int(m[2]))
    if m := re.search(r"\b(\d{1,2}) ([a-z]+) (20\d\d)\b", plain):  # 28 nov. 2025
        if m[2] in _MONTHS:
            return _valid(int(m[3]), _MONTHS[m[2]], int(m[1]))
    return None


def _excel_date(text: str) -> date | None:
    """Date d'une cellule Excel stockée en nombre de jours depuis le 30/12/1899."""
    try:
        days = Decimal(text)
        # Bornes d'abord : `int()` d'un nombre démesuré (« 1e999999999 ») ne finirait pas.
        if not 36_526 <= days < 73_052:  # 2000 à 2099
            return None
    except InvalidOperation:  # texte, ou NaN
        return None
    return date.fromordinal(date(1899, 12, 30).toordinal() + int(days))


# --- Lecture des formats -----------------------------------------------------------------


class _Declaration(Exception):
    pass


class _TooManyElements(Exception):
    pass


def _refuse(*_args) -> None:
    raise _Declaration


def _strict_parse(data: bytes) -> ElementTree.Element:
    """Analyse qui refuse toute DOCTYPE ou déclaration d'entité, vue par l'analyseur lui-même
    (donc quel que soit l'encodage du fichier). Expat en direct : l'analyseur d'ElementTree,
    écrit en C, ne laisse pas poser ces crochets."""
    builder = ElementTree.TreeBuilder()
    parser = pyexpat.ParserCreate(namespace_separator="}")
    parser.buffer_text = True

    @lru_cache(maxsize=1000)  # le même nom revient à chaque cellule : une seule copie en mémoire
    def name(raw: str) -> str:
        return "{" + raw if "}" in raw else raw  # « ns}tag » -> « {ns}tag », comme ElementTree

    def namespace(_prefix: str | None, uri: str | None) -> None:
        # Expat recopie l'adresse d'un espace de noms devant chaque balise qui s'en sert.
        if len(uri or "") > MAX_CELL:
            raise _TooManyElements

    count = attributes = 0

    def start(tag: str, attrs: dict[str, str]) -> None:
        nonlocal count, attributes
        count += 1
        attributes += len(attrs)
        # Vu pendant la lecture, avant de remplir la mémoire.
        if count > MAX_ELEMENTS or attributes > MAX_ATTRIBUTES:
            raise _TooManyElements
        builder.start(name(tag), {name(k): v for k, v in attrs.items()})

    parser.StartNamespaceDeclHandler = namespace
    parser.StartElementHandler = start
    parser.EndElementHandler = lambda tag: builder.end(name(tag))
    parser.CharacterDataHandler = builder.data
    parser.StartDoctypeDeclHandler = _refuse
    parser.EntityDeclHandler = _refuse
    try:
        for begin in range(0, len(data), READ_CHUNK):
            end = begin + READ_CHUNK
            parser.Parse(data[begin:end], False)
            if end - parser.CurrentByteIndex > MAX_TAG_BYTES:  # une seule balise, sans fin
                raise _TooManyElements
        parser.Parse(b"", True)
    except _Declaration:
        raise CompositionError("Fichier refusé : il déclare des entités XML.") from None
    except _TooManyElements:
        raise CompositionError("Fichier refusé : il contient bien trop de cellules.") from None
    except pyexpat.ExpatError as error:
        raise ElementTree.ParseError(str(error)) from None
    return builder.close()


def _parse_xml(data: bytes) -> ElementTree.Element:
    """XML sans DOCTYPE (aucune entité déclarée, donc ni « billion laughs » ni entité externe).

    Le « .xls » d'iShares contient parfois un « & » nu : on le réécrit en « &amp; » et on
    relit une fois.
    """
    try:
        return _strict_parse(data)
    except ElementTree.ParseError:
        fixed = re.sub(rb"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", b"&amp;", data)
        try:
            return _strict_parse(fixed)
        except ElementTree.ParseError:
            raise CompositionError("Fichier illisible : son XML est abîmé.") from None


def _column_index(ref: str) -> int:
    """« C12 » -> 2 (colonnes comptées depuis 0) ; -1 sans lettre."""
    index = 0
    for char in ref[:4]:  # trois lettres au plus dans Excel (XFD)
        if not ("A" <= char.upper() <= "Z"):
            break
        index = index * 26 + ord(char.upper()) - ord("A") + 1
    return index - 1


def _cell_text(parts: Iterable[str]) -> str:
    """Texte d'une cellule, coupé à MAX_CELL : un texte énorme cité par chaque ligne serait
    sinon recopié et relu autant de fois."""
    return "".join(parts).strip()[:MAX_CELL].rstrip()


def _small_int(text: str) -> int:
    """Entier positif de neuf chiffres au plus (numéro de texte ou de colonne), sinon -1."""
    text = text.strip()
    return int(text) if re.fullmatch(r"[0-9]{1,9}", text) else -1


_NS_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_NS_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_NS_PKG = "{http://schemas.openxmlformats.org/package/2006/relationships}"


# Excel garde une date comme un nombre de jours : seul le format de la cellule la distingue d'un
# montant. Formats de date fournis par Excel, puis ceux du classeur (« dd/mm/yyyy »).
_DATE_FORMATS = {*range(14, 18), 22, *range(27, 37), *range(50, 59)}


def _date_styles(styles: ElementTree.Element) -> set[int]:
    """Numéros des styles de cellule qui affichent une date."""
    custom = set()
    for fmt in styles.iter(f"{_NS_MAIN}numFmt"):
        # Hors texte entre guillemets, caractère échappé et [couleur] : un « d » ou un « y ».
        code = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', "", fmt.get("formatCode", "")[:MAX_CELL])
        if re.search(r"[dy]", code, re.IGNORECASE):
            custom.add(_small_int(fmt.get("numFmtId", "")))
    cells = styles.find(f"{_NS_MAIN}cellXfs")
    formats = [] if cells is None else cells.findall(f"{_NS_MAIN}xf")
    return {
        i
        for i, xf in enumerate(formats)
        if (n := _small_int(xf.get("numFmtId", ""))) in _DATE_FORMATS or n in custom
    }


def _typed_number(text: str, is_date: bool, since: date) -> str:
    """Nombre d'une cellule : date en AAAA-MM-JJ, avec l'heure s'il y en a une (elle sépare deux
    échanges d'un même jour), sinon les 15 chiffres qu'Excel affiche
    (« 0.30000000000000004 » redevient « 0.3 »), sans notation scientifique."""
    try:
        number = Decimal(text)
        if is_date and 0 < number < 2_958_466:  # 31/12/9999
            start = datetime.combine(since, time())
            moment = start + timedelta(seconds=int((number * 86_400).to_integral_value()))
            if number < 1:
                return moment.time().isoformat()
            return (
                moment.isoformat(sep=" ") if moment.time() != time() else moment.date().isoformat()
            )
        if not number.is_finite() or abs(number.adjusted()) > 30:
            return text
        rounded = Context(prec=15).plus(number)
        return f"{rounded.normalize():f}" if rounded else "0"
    except (InvalidOperation, OverflowError):
        return text


def read_xlsx(data: bytes, typed: bool = False) -> list[list[str]]:
    """Première feuille d'un .xlsx, cellules en texte (nombres tels qu'écrits dans le XML).
    `typed` (import d'opérations, D-195) : dates et nombres comme Excel les affiche."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise CompositionError("Fichier .xlsx illisible.") from None
    with archive:
        infos = archive.infolist()
        if len(infos) > 500 or sum(i.file_size for i in infos) > MAX_UNZIPPED_BYTES:
            raise CompositionError(_TOO_BIG)
        names = {i.filename for i in infos}

        def part(name: str) -> bytes:
            # La taille annoncée (file_size) peut mentir : on décompresse par petits morceaux et
            # on compte ce qui sort. Excel n'emploie que ces deux compressions ; les autres
            # (bzip2, LZMA) ne savent pas s'arrêter en route.
            info = archive.getinfo(name)
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise CompositionError("Fichier .xlsx illisible.")
            out = bytearray()
            try:
                with archive.open(info) as stream:
                    while chunk := stream.read(READ_CHUNK):
                        out += chunk
                        if len(out) > MAX_UNZIPPED_BYTES:
                            raise CompositionError(_TOO_BIG)
            except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, zlib.error):
                # CRC faux, archive chiffrée ou coupée.
                raise CompositionError("Fichier .xlsx illisible.") from None
            return bytes(out)

        sheet = "xl/worksheets/sheet1.xml"
        dated: set[int] = set()
        since = date(1899, 12, 30)
        if typed and "xl/styles.xml" in names:
            dated = _date_styles(_parse_xml(part("xl/styles.xml")))
        if "xl/workbook.xml" in names and "xl/_rels/workbook.xml.rels" in names:
            workbook = _parse_xml(part("xl/workbook.xml"))
            properties = workbook.find(f"{_NS_MAIN}workbookPr")
            if properties is not None and properties.get("date1904") in ("1", "true"):
                since = date(1904, 1, 1)  # classeurs des anciens Excel pour Mac
            first = workbook.find(f"{_NS_MAIN}sheets/{_NS_MAIN}sheet")
            rels = _parse_xml(part("xl/_rels/workbook.xml.rels"))
            if first is not None:
                rel_id = first.get(f"{_NS_REL}id")
                for rel in rels.iter(f"{_NS_PKG}Relationship"):
                    if rel.get("Id") == rel_id:
                        target = rel.get("Target", "").lstrip("/")
                        sheet = target if target.startswith("xl/") else f"xl/{target}"
        if sheet not in names:
            raise CompositionError("Fichier .xlsx sans feuille lisible.")
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            for item in _parse_xml(part("xl/sharedStrings.xml")).findall(f"{_NS_MAIN}si"):
                shared.append(_cell_text(t.text or "" for t in item.iter(f"{_NS_MAIN}t")))
        root = _parse_xml(part(sheet))

    rows: list[list[str]] = []
    # Enfants directs seulement : parcourir tout le contenu de lignes imbriquées ne finirait pas.
    for row in root.findall(f"{_NS_MAIN}sheetData/{_NS_MAIN}row"):
        cells: list[str] = []
        for cell in row.findall(f"{_NS_MAIN}c"):
            ref = cell.get("r")
            index = _column_index(ref) if ref else len(cells)
            kind = cell.get("t")
            value = cell.find(f"{_NS_MAIN}v")
            if kind == "inlineStr":
                text = _cell_text(t.text or "" for t in cell.iter(f"{_NS_MAIN}t"))
            elif value is None or value.text is None:
                text = ""
            elif kind == "s":
                position = _small_int(value.text)
                text = shared[position] if 0 <= position < len(shared) else ""
            else:
                text = _cell_text([value.text])
                if typed and kind in (None, "n"):
                    text = _typed_number(text, _small_int(cell.get("s", "")) in dated, since)
            if not 0 <= index <= MAX_COLUMNS:
                continue
            cells.extend([""] * (index - len(cells)))
            if index < len(cells):
                cells[index] = text
            else:
                cells.append(text)
        if any(cells):
            rows.append(cells)
        if len(rows) > MAX_ROWS:
            raise CompositionError(f"Ce fichier a trop de lignes ({MAX_ROWS} au plus).")
    return rows


_NS_SS = "{urn:schemas-microsoft-com:office:spreadsheet}"


def read_spreadsheetml(data: bytes) -> list[list[str]]:
    """Première feuille d'un classeur Excel 2003 en XML (le « .xls » d'iShares)."""
    root = _parse_xml(data.lstrip(b"\xef\xbb\xbf"))
    worksheet = root.find(f"{_NS_SS}Worksheet")
    table = worksheet.find(f"{_NS_SS}Table") if worksheet is not None else None
    if table is None:
        raise CompositionError("Classeur Excel 2003 sans feuille lisible.")
    rows: list[list[str]] = []
    for row in table.findall(f"{_NS_SS}Row"):
        cells: list[str] = []
        for cell in row.findall(f"{_NS_SS}Cell"):
            index = _small_int(cell.get(f"{_NS_SS}Index", ""))
            if index > 0:
                cells.extend([""] * (min(index, MAX_COLUMNS) - 1 - len(cells)))
            value = cell.find(f"{_NS_SS}Data")
            cells.append(_cell_text(value.itertext()) if value is not None else "")
        if any(cells):
            rows.append(cells)
        if len(rows) > MAX_ROWS:
            raise CompositionError(f"Ce fichier a trop de lignes ({MAX_ROWS} au plus).")
    return rows


def read_table(data: bytes) -> tuple[str, list[list[str]]]:
    """(format, lignes) d'un fichier déposé, format reconnu à son contenu et non à son nom."""
    if not data:
        raise CompositionError("Ce fichier est vide.")
    if len(data) > MAX_FILE_BYTES:
        raise CompositionError("Ce fichier est trop gros (10 Mo au plus).")
    if data.startswith(b"PK\x03\x04"):
        return "xlsx", read_xlsx(data)
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise CompositionError(
            "Ancien format Excel (.xls) non lu : ouvre-le dans Excel ou LibreOffice et "
            "enregistre-le en .xlsx ou en CSV."
        )
    head = data[:2048].lstrip(b"\xef\xbb\xbf").lstrip()
    if head.startswith(b"<"):
        if b"urn:schemas-microsoft-com:office:spreadsheet" not in data[:8192]:
            raise CompositionError("Fichier XML non reconnu : ce n'est pas un classeur Excel.")
        return "xls-xml", read_spreadsheetml(data)
    try:
        rows = read_rows(decode(data), limit=MAX_ROWS)
    except CsvError as error:
        raise CompositionError(str(error)) from None
    if len(rows) > MAX_ROWS:
        raise CompositionError(f"Ce fichier a trop de lignes ({MAX_ROWS} au plus).")
    return "csv", [[cell[:MAX_CELL] for cell in row] for row in rows]


def spreadsheet_text(data: bytes, limit: int = 2_000_000) -> str | None:
    """Classeur Excel en texte séparé par des tabulations, que l'import CSV lit comme des lignes
    collées depuis un tableur (D-195) ; None au-delà de `limit` caractères. Compté ligne par ligne :
    un petit classeur peut répéter un long texte dans des milliers de cellules."""
    if data.startswith(b"PK\x03\x04"):
        try:
            rows = read_xlsx(data, typed=True)
        except CompositionError as error:
            raise CompositionError(f"{error} Enregistre-le en CSV et réessaie.") from None
    else:
        rows = read_table(data)[1]
    out = io.StringIO()
    writer = csv.writer(out, delimiter="\t", lineterminator="\n")
    # Toutes les lignes à la même largeur : sans tabulation en première ligne, l'import devinerait
    # un autre séparateur, par exemple la virgule d'un nom.
    width = max(map(len, rows), default=0)
    for row in rows:
        writer.writerow([" ".join(cell.split()) for cell in row] + [""] * (width - len(row)))
        if out.tell() > limit:
            return None
    return out.getvalue()


# --- Répartition -------------------------------------------------------------------------


@dataclass
class Composition:
    """Répartition lue : `countries` en % (total 100, au centième), plus grosse part d'abord."""

    file_format: str
    countries: dict[str, Decimal]
    as_of: date | None
    by_isin: bool  # pays déduits des ISIN (fichier sans colonne de pays) : moins précis
    lines_used: int
    lines_ignored: int
    weight_ignored: Decimal  # part du fichier non retenue (liquidités, dérivés, pays inconnu), en %
    unknown_countries: list[str] = field(default_factory=list)  # noms non reconnus, pour l'aperçu
    # ETF synthétique (D-158) : le fichier décrit le panier détenu, pas l'indice suivi.
    synthetic: bool = False
    index_name: str | None = None  # ligne du swap sur l'indice (iShares), si le fichier la donne
    fund_name: str | None = None  # nom du fonds lu en tête du fichier
    isin: str | None = None  # ISIN du fonds lu en tête du fichier (Amundi), pour remplir la fiche
    currency: str | None = None  # devise de référence du fonds
    # Secteurs (D-159), en % comme les pays ; vide si le fichier n'a pas de colonne de secteur.
    sectors: dict[str, Decimal] = field(default_factory=dict)


def _round_to_hundred(weights: dict[str, Decimal]) -> dict[str, Decimal]:
    """Parts en % arrondies au centième, total exactement 100 (écart reporté sur la plus grosse)."""
    total = sum(weights.values())
    shares = {
        code: (value * HUNDRED / total).quantize(CENT, ROUND_HALF_UP)
        for code, value in weights.items()
    }
    shares = {code: value for code, value in shares.items() if value > 0}
    if shares:
        biggest = max(shares, key=lambda code: shares[code])
        shares[biggest] += HUNDRED - sum(shares.values())
    return dict(sorted(shares.items(), key=lambda item: (-item[1], item[0])))


def parse_composition(data: bytes) -> Composition:
    """Répartition par pays d'un fichier de positions d'ETF."""
    file_format, rows = read_table(data)
    columns = find_columns(rows)

    as_of = None
    for row in rows[: columns.header_row]:
        for cell in row:
            as_of = find_date(cell) or (_excel_date(cell) if file_format == "xlsx" else None)
            if as_of:
                break
        if as_of:
            break

    head = _preamble(rows[: columns.header_row])
    fund_name, synthetic = head.fund_name, head.synthetic
    index_name = None
    positive = negative = Decimal(0)
    by_isin = columns.country is None
    weights: dict[str, Decimal] = {}
    ignored_weight = Decimal(0)
    used = ignored = 0
    unknown: dict[str, None] = {}
    by_sector: dict[str, Decimal] = {}
    for row in rows[columns.header_row + 1 :]:
        cell = row[columns.weight] if columns.weight < len(row) else ""
        weight = parse_weight(cell)
        if weight is None or weight == 0:
            continue  # ligne de total, de note de bas de page, ou vide
        kind = (
            row[columns.asset_class]
            if columns.asset_class is not None and columns.asset_class < len(row)
            else ""
        )
        place = (
            row[columns.country]
            if columns.country is not None and columns.country < len(row)
            else ""
        )
        label = row[columns.name] if columns.name is not None and columns.name < len(row) else ""
        if weight > 0:
            positive += weight
        else:
            negative -= weight
        # Swap sur l'indice (iShares) : une ligne « ... INDEX » qui pèse presque tout le fonds.
        if re.search(r"\b(index|indice)\b", _plain(label)) and index_name is None:
            index_name = label.strip()
            ignored += 1
            ignored_weight += weight
            continue
        if NOT_A_STOCK.search(_plain(kind)) or NOT_A_STOCK.search(_plain(place)):
            ignored += 1
            ignored_weight += weight
            continue
        if columns.sector is not None and columns.sector < len(row):
            text = row[columns.sector].strip()
            if text and text not in {"-", "--"} and not NOT_A_STOCK.search(_plain(text)):
                key = secteurs.secteur(text) or secteurs.AUTRES
                by_sector[key] = by_sector.get(key, Decimal(0)) + weight
        if by_isin:
            isin = row[columns.isin].strip().upper() if columns.isin < len(row) else ""
            code = isin[:2] if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", isin) else None
            code = code if code in COUNTRIES else None
        else:
            code = country_code(place)
            if code is None and place.strip() and place.strip() not in {"-", "--"}:
                unknown[place.strip()] = None
        if code is None:
            ignored += 1
            ignored_weight += weight
            continue
        weights[code] = weights.get(code, Decimal(0)) + weight
        used += 1

    weights = {code: value for code, value in weights.items() if value > 0}
    kept = sum(weights.values(), Decimal(0))
    # Positions vendues à découvert (poids négatifs) pour plus d'un dixième du fonds : panier
    # échangé contre l'indice par un swap.
    if index_name or negative > positive / 10:
        synthetic = True
    if kept <= 0 and not synthetic:
        raise CompositionError(
            "Aucun pays reconnu dans ce fichier : les lignes ne donnent ni pays connu ni ISIN."
        )
    total = kept + ignored_weight
    by_sector = {key: value for key, value in by_sector.items() if value > 0}
    return Composition(
        file_format=file_format,
        countries=_round_to_hundred(weights) if kept > 0 else {},
        as_of=as_of,
        by_isin=by_isin,
        lines_used=used,
        lines_ignored=ignored,
        weight_ignored=max(
            Decimal(0),
            (ignored_weight * HUNDRED / total).quantize(CENT, ROUND_HALF_UP) if total else HUNDRED,
        ),
        unknown_countries=list(unknown)[:20],
        synthetic=synthetic,
        index_name=index_name,
        fund_name=fund_name,
        isin=head.isin,
        currency=head.currency,
        sectors=_round_to_hundred(by_sector) if by_sector else {},
    )


@dataclass
class _Head:
    fund_name: str | None = None
    synthetic: bool = False
    isin: str | None = None
    currency: str | None = None


def _preamble(rows: list[list[str]]) -> _Head:
    """Nom, ISIN, devise du fonds et réplication synthétique annoncée, lus dans les lignes
    avant l'en-tête (« Nom du fonds | ... », « Code ISIN | ... » chez Amundi ; nom seul en
    tête chez iShares)."""
    head = _Head()
    for row in rows:
        cells = [cell.strip() for cell in row if cell.strip()]
        if not cells:
            continue
        key = _plain(cells[0])
        value = cells[1] if len(cells) > 1 else ""
        if key in {"nom du fonds", "fund name", "nom du fond", "fonds", "fund"} and value:
            head.fund_name = value[:120]
        elif key in {"code isin", "isin", "isin code"} and re.fullmatch(ISIN_RE, value.upper()):
            head.isin = value.upper()
        elif re.search(r"\b(devise|currency)\b", key) and re.fullmatch(r"[A-Z]{3}", value):
            head.currency = value
        elif re.search(r"\breplication\b", key) and re.search(r"synth", _plain(value)):
            head.synthetic = True
        elif head.fund_name is None and len(cells) == 1 and re.search(r"\b(ucits|etf)\b", key):
            if re.search(r"\b(ucits|msci|s p|index|world|monde)\b", key):
                head.fund_name = cells[0][:120]
    return head


# Pays d'Europe (au sens des indices : Europe développée et émergente).
EUROPE = frozenset(
    "FR DE GB IE NL BE LU CH AT IT ES PT GR SE NO DK FI IS PL CZ HU RO SK SI HR EE LV LT MT CY "
    "JE GG IM".split()
)
# Noms d'indices dont l'exposition n'est pas surtout européenne.
_NOT_EUROPEAN_INDEX = re.compile(
    r"\b(world|monde|acwi|all country|s p 500|sp 500|s p500|sp500|nasdaq|usa|us|"
    r"emerging|emergents?|em|japan|japon|asia|asie|pacific|pacifique|china|chine|india|inde)\b"
)


def looks_like_substitute_basket(asset_name: str, countries: dict[str, Decimal]) -> bool:
    """ETF synthétique probable : nom d'un indice non européen, fichier surtout européen.

    Un ETF éligible au PEA sur le MSCI World ou le S&P 500 détient des actions européennes
    (panier de substitution) et reçoit la performance de l'indice par un swap : son fichier de
    positions ne dit rien de son exposition réelle.
    """
    if not _NOT_EUROPEAN_INDEX.search(_plain(asset_name)):
        return False
    europe = sum((share for code, share in countries.items() if code in EUROPE), Decimal(0))
    return europe >= Decimal(70)
