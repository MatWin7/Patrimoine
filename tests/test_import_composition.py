"""Lecture du fichier de positions d'un ETF (D-158). Fichiers FICTIFS, formats imités."""
# ruff: noqa: E501  (lignes de fichiers imités, gardées telles quelles)

import io
import zipfile
from datetime import date
from decimal import Decimal

import pytest

from app.importers import csv_generique
from app.importers.composition import (
    CompositionError,
    country_code,
    find_date,
    looks_like_substitute_basket,
    parse_composition,
    parse_weight,
    read_table,
)

# Imite l'export CSV d'iShares : quelques lignes avant l'en-tête, liquidités en fin de fichier.
ISHARES_CSV = """﻿iShares Fictif Monde UCITS ETF
Fund Holdings as of,"Nov 28, 2025"
Inception Date,"Sep 25, 2009"

Ticker,Name,Sector,Asset Class,Market Value,Weight (%),Notional Value,Nominal,Price,Location,Exchange,Currency,FX Rate,Market Currency
"AAA","ALPHA CORP","Information Technology","Equity","1,000,000.00","50.00","1,000,000.00","10,000","100.00","United States","NASDAQ","USD","1.00","USD"
"BBB","BETA SA","Industrials","Equity","400,000.00","20.00","400,000.00","4,000","100.00","France","Euronext","EUR","0.95","EUR"
"CCC","GAMMA KK","Consumer","Equity","300,000.00","15.00","300,000.00","3,000","100.00","Japan","Tokyo","JPY","150","JPY"
"DDD","DELTA CO","Financials","Equity","200,000.00","10.00","200,000.00","2,000","100.00","Korea (South)","Seoul","KRW","1400","KRW"
"EUR","EUR CASH","Cash and/or Derivatives","Cash","100,000.00","5.00","100,000.00","100,000","100.00","European Union","-","EUR","1.00","EUR"

"The content contained herein is fictitious."
"""

# Imite un export français (séparateur « ; », virgule décimale, en-têtes français).
FRENCH_CSV = """Composition du fonds au 28/11/2025
Nom;Code ISIN;Classe d'actifs;Pays;Poids
Alpha;US0000000001;Action;Etats-Unis;60,5 %
Beta;FR0000000002;Action;France;29,5 %
Liquidités;;Liquidités;;10,0 %
"""


def _xlsx(rows: list[list[str]], shared: bool = True) -> bytes:
    """Petit .xlsx fait à la main : chaînes partagées pour le texte, nombres en valeur."""
    strings: list[str] = []
    sheet_rows = []
    for r, row in enumerate(rows, start=1):
        cells = []
        for c, value in enumerate(row):
            ref = f"{chr(ord('A') + c)}{r}"
            if value == "":
                continue
            try:
                Decimal(value)
                cells.append(f'<c r="{ref}"><v>{value}</v></c>')
            except ArithmeticError:
                if shared:
                    strings.append(value)
                    cells.append(f'<c r="{ref}" t="s"><v>{len(strings) - 1}</v></c>')
                else:
                    cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>')
        sheet_rows.append(f'<row r="{r}">{"".join(cells)}</row>')
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006/relationships"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>'
            '<sheet name="Positions" sheetId="1" r:id="rId7"/></sheets></workbook>',
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<Relationships xmlns="{pkg}"><Relationship Id="rId7" '
            'Target="worksheets/feuille.xml" Type="x"/></Relationships>',
        )
        archive.writestr(
            "xl/sharedStrings.xml",
            f'<sst xmlns="{main}">' + "".join(f"<si><t>{s}</t></si>" for s in strings) + "</sst>",
        )
        archive.writestr(
            "xl/worksheets/feuille.xml",
            f'<worksheet xmlns="{main}"><sheetData>{"".join(sheet_rows)}</sheetData></worksheet>',
        )
    return buffer.getvalue()


def test_ishares_csv():
    result = parse_composition(ISHARES_CSV.encode("utf-8"))
    assert result.file_format == "csv"
    assert result.as_of == date(2025, 11, 28)
    assert not result.by_isin
    # Liquidités ignorées, reste remis à 100 % : 50/95, 20/95, 15/95, 10/95.
    assert result.countries == {
        "US": Decimal("52.63"),
        "FR": Decimal("21.05"),
        "JP": Decimal("15.79"),
        "KR": Decimal("10.53"),
    }
    assert sum(result.countries.values()) == Decimal(100)
    assert (result.lines_used, result.lines_ignored) == (4, 1)
    assert result.weight_ignored == Decimal("5.00")


def test_french_csv_cp1252():
    result = parse_composition(FRENCH_CSV.encode("cp1252"))
    assert result.as_of == date(2025, 11, 28)
    assert result.countries == {"US": Decimal("67.22"), "FR": Decimal("32.78")}
    assert result.lines_ignored == 1


def test_xlsx_fraction_weights_and_excel_date():
    # Imite Xtrackers : poids en fraction (0,6 = 60 %), date en nombre de jours Excel.
    rows = [
        ["Fonds fictif", "", "", ""],
        ["As of", "46000", "", ""],
        ["Name", "ISIN", "Country", "Weighting"],
        ["Alpha", "US0000000001", "United States", "0.6"],
        ["Beta", "DE0000000002", "Germany", "0.3"],
        ["Gamma", "CH0000000003", "Switzerland", "0.1"],
    ]
    result = parse_composition(_xlsx(rows))
    assert result.file_format == "xlsx"
    assert result.as_of == date(2025, 12, 9)
    assert result.countries == {
        "US": Decimal("60.00"),
        "DE": Decimal("30.00"),
        "CH": Decimal("10.00"),
    }


def test_xlsx_inline_strings():
    rows = [["Nom", "Pays", "Poids"], ["Alpha", "Japon", "70"], ["Beta", "Inde", "30"]]
    result = parse_composition(_xlsx(rows, shared=False))
    assert result.countries == {"JP": Decimal("70.00"), "IN": Decimal("30.00")}


SPREADSHEETML = """<?xml version="1.0"?>
<?mso-application progid="Excel.Sheet"?>
<ss:Workbook xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">
<ss:Worksheet ss:Name="Holdings"><ss:Table>
<ss:Row><ss:Cell><ss:Data ss:Type="String">Fund Holdings as of</ss:Data></ss:Cell>
<ss:Cell><ss:Data ss:Type="String">28/Nov/2025</ss:Data></ss:Cell></ss:Row>
<ss:Row><ss:Cell><ss:Data ss:Type="String">Name</ss:Data></ss:Cell>
<ss:Cell><ss:Data ss:Type="String">Asset Class</ss:Data></ss:Cell>
<ss:Cell><ss:Data ss:Type="String">Weight (%)</ss:Data></ss:Cell>
<ss:Cell><ss:Data ss:Type="String">Location</ss:Data></ss:Cell></ss:Row>
<ss:Row><ss:Cell><ss:Data ss:Type="String">ALPHA & BETA</ss:Data></ss:Cell>
<ss:Cell><ss:Data ss:Type="String">Equity</ss:Data></ss:Cell>
<ss:Cell><ss:Data ss:Type="Number">80</ss:Data></ss:Cell>
<ss:Cell><ss:Data ss:Type="String">United Kingdom</ss:Data></ss:Cell></ss:Row>
<ss:Row><ss:Cell><ss:Data ss:Type="String">GAMMA</ss:Data></ss:Cell>
<ss:Cell ss:Index="3"><ss:Data ss:Type="Number">20</ss:Data></ss:Cell>
<ss:Cell><ss:Data ss:Type="String">Netherlands</ss:Data></ss:Cell></ss:Row>
</ss:Table></ss:Worksheet></ss:Workbook>
"""


def test_ishares_xls_is_xml_with_bare_ampersand():
    result = parse_composition(SPREADSHEETML.encode("utf-8"))
    assert result.file_format == "xls-xml"
    assert result.as_of == date(2025, 11, 28)
    assert result.countries == {"GB": Decimal("80.00"), "NL": Decimal("20.00")}


def test_amundi_synthetic_xlsx():
    # Imite l'export Amundi : en-tête du fonds, réplication annoncée, poids en fraction.
    rows = [
        ["", "Amundi ETF"],
        ["", "Nom du fonds", "Fonds fictif PEA Monde (MSCI World) UCITS ETF"],
        ["", "Code ISIN", "FR0000000099"],
        ["", "Méthode de réplication", "Synthetic"],
        ["", "Devise de référence", "EUR"],
        ["", "Encours au 27/11/2026", "1 000 M EUR"],
        ["", "Code ISIN", "Nom", "Classe d'actifs", "Devise", "Poids", "Secteur", "Pays"],
        ["", "DE0000000001", "ALPHA AG", "EQUITY", "EUR", "0.6", "Tech", "Allemagne"],
        ["", "US0000000002", "BETA INC", "EQUITY", "USD", "0.4", "Tech", "États-Unis"],
        ["", "", "", "CASH", "EUR", "-0.0001", "", ""],
    ]
    result = parse_composition(_xlsx(rows))
    assert result.synthetic
    assert result.fund_name == "Fonds fictif PEA Monde (MSCI World) UCITS ETF"
    assert (result.isin, result.currency) == ("FR0000000099", "EUR")
    assert result.as_of == date(2026, 11, 27)
    assert result.countries == {"DE": Decimal("60.00"), "US": Decimal("40.00")}
    assert result.weight_ignored == Decimal(0)  # liquidités négatives : jamais une part < 0


# Imite le « .xls » d'iShares en français, pour un ETF à swap : ligne de l'indice (100 %),
# panier détenu, puis le même panier en négatif. Deux BOM en tête, comme le vrai fichier.
def _ishares_swap_xml() -> bytes:
    def row(*cells):
        return (
            "<ss:Row>"
            + "".join(f'<ss:Cell><ss:Data ss:Type="String">{c}</ss:Data></ss:Cell>' for c in cells)
            + "</ss:Row>"
        )

    lines = [
        row("iShares Fictif Monde Swap PEA UCITS ETF"),
        row("Fund Holdings as of", "30/nov./2026"),
        row("Ticker", "Nom", "Secteur", "Classe d’actif", "Pondération (%)", "Lieu"),
        row("IDX", "MSCI WORLD GROSS TR INDEX EURO", "Autres", "Actions", "100.01", "Etats-Unis"),
        row("A", "ALPHA AG", "Industries", "Actions", "60", "Allemagne"),
        row("B", "BETA NV", "Industries", "Actions", "40", "Pays-Bas"),
        row(
            "EUR", "EUR CASH", "Liquidités", "Marchés monétaires (tous)", "0.2", "Union Européenne"
        ),
        row("A", "ALPHA AG", "Industries", "Actions", "-60", "Allemagne"),
        row("B", "BETA NV", "Industries", "Actions", "-40", "Pays-Bas"),
    ]
    xml = (
        '<?xml version="1.0"?><ss:Workbook xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">'
        '<ss:Worksheet ss:Name="Holdings"><ss:Table>'
        + "".join(lines)
        + "</ss:Table></ss:Worksheet></ss:Workbook>"
    )
    return b"\xef\xbb\xbf\xef\xbb\xbf" + xml.encode("utf-8")


def test_ishares_swap_xls_detected():
    result = parse_composition(_ishares_swap_xml())
    assert result.synthetic
    assert result.index_name == "MSCI WORLD GROSS TR INDEX EURO"
    assert result.fund_name == "iShares Fictif Monde Swap PEA UCITS ETF"
    assert result.as_of == date(2026, 11, 30)
    assert result.countries == {}  # panier et swap s'annulent : rien à reporter


def test_countries_from_isin_when_no_country_column():
    data = b"Name,ISIN,Weight\nA,US0000000001,50\nB,GB0000000002,30\nC,XS0000000003,20\n"
    result = parse_composition(data)
    assert result.by_isin
    assert result.countries == {"US": Decimal("62.50"), "GB": Decimal("37.50")}
    assert result.lines_ignored == 1  # XS : pas un pays


def test_unknown_country_listed():
    data = b"Name,Country,Weight\nA,France,50\nB,Atlantide,50\n"
    result = parse_composition(data)
    assert result.countries == {"FR": Decimal("100.00")}
    assert result.unknown_countries == ["Atlantide"]
    assert result.weight_ignored == Decimal("50.00")


def test_rounding_sums_to_hundred():
    data = b"Name,Country,Weight\nA,France,1\nB,Italy,1\nC,Spain,1\n"
    result = parse_composition(data)
    assert sum(result.countries.values()) == Decimal(100)
    assert result.countries["FR"] == Decimal("33.34")


@pytest.mark.parametrize(
    "data, message",
    [
        (b"", "vide"),
        (b"\xd0\xcf\x11\xe0" + b"\0" * 100, "xlsx ou en CSV"),
        (b"Name,Sector\nA,Tech\n", "Colonnes introuvables"),
        (b"Name,Country,Weight\nA,Atlantide,100\n", "Aucun pays"),
        (
            b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]>'
            b'<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet">&a;</Workbook>',
            "entités",
        ),
        (b"<html><body>Erreur</body></html>", "non reconnu"),
        (b"PK\x03\x04pas un zip", "illisible"),
    ],
)
def test_refused_files(data, message):
    with pytest.raises(CompositionError, match=message):
        parse_composition(data)


_DTD = '<!DOCTYPE x [<!ENTITY a "b">]><Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet">&a;</Workbook>'


@pytest.mark.parametrize(
    "data",
    [
        ('<?xml version="1.0" encoding="UTF-16"?>' + _DTD).encode("utf-16"),
        # Commentaire de remplissage avant la DOCTYPE.
        (
            '<?xml version="1.0"?><!--' + "x" * 5000 + "--><!DOCTYPE x>" + _DTD.split(">", 1)[1]
        ).encode()
        + b"<!-- urn:schemas-microsoft-com:office:spreadsheet -->",
    ],
)
def test_declarations_refused_by_the_parser(data):
    from app.importers.composition import _parse_xml

    with pytest.raises(CompositionError, match="entités"):
        _parse_xml(data)


def test_broken_zip_member_refused():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/worksheets/sheet1.xml", b"<worksheet/>" * 100)
    data = bytearray(buffer.getvalue())
    data[60] ^= 0xFF  # octet compressé abîmé
    with pytest.raises(CompositionError, match="illisible"):
        read_table(bytes(data))


def test_zip_bomb_refused():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/worksheets/sheet1.xml", b"\0" * (61 * 1024 * 1024))
    with pytest.raises(CompositionError, match="trop gros"):
        read_table(buffer.getvalue())


def test_too_big_file_refused():
    with pytest.raises(CompositionError, match="trop gros"):
        read_table(b"a" * (10 * 1024 * 1024 + 1))


@pytest.mark.parametrize(
    "text, expected",
    [
        ("United States", "US"),
        ("États-Unis", "US"),
        ("Korea (South)", "KR"),
        ("corée du sud", "KR"),
        ("US", "US"),
        ("European Union", None),
        ("", None),
    ],
)
def test_country_code(text, expected):
    assert country_code(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("4,85 %", Decimal("4.85")),
        ("1,234.5", Decimal("1234.5")),
        ("0.0485", Decimal("0.0485")),
        ("-", None),
        ("abc", None),
    ],
)
def test_parse_weight(text, expected):
    assert parse_weight(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Nov 28, 2025", date(2025, 11, 28)),
        ("au 28 nov. 2025", date(2025, 11, 28)),
        ("2025-11-28", date(2025, 11, 28)),
        ("28.11.2025", date(2025, 11, 28)),
        ("Inception", None),
    ],
)
def test_find_date(text, expected):
    assert find_date(text) == expected


def test_substitute_basket_detected():
    europe = {"DE": Decimal(40), "FR": Decimal(35), "NL": Decimal(25)}
    assert looks_like_substitute_basket("Amundi PEA MSCI World (fictif)", europe)
    assert looks_like_substitute_basket("ETF S&P 500 fictif", europe)
    assert not looks_like_substitute_basket("ETF Stoxx Europe 600 fictif", europe)
    world = {"US": Decimal(70), "FR": Decimal(30)}
    assert not looks_like_substitute_basket("ETF MSCI World fictif", world)


# --- Route /api/geo/composition ---------------------------------------------------------


@pytest.fixture
def client(db_file):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app, base_url="http://localhost") as test_client:
        yield test_client


def _post(client, data: bytes, name: str = ""):
    return client.post(
        "/api/geo/composition",
        params={"name": name},
        content=data,
        headers={"Content-Type": "application/octet-stream"},
    )


def test_api_composition(client):
    res = _post(client, ISHARES_CSV.encode("utf-8"), "ETF fictif Monde")
    assert res.status_code == 200
    body = res.json()
    assert body["as_of"] == "2025-11-28"
    assert body["parts"][0] == {"country": "US", "weight": "52.63"}
    assert body["weight_ignored"] == "5.00"
    assert body["substitute"] is False
    # Rien n'est enregistré : la fiche de l'actif garde sa répartition.
    assert client.get("/api/geo").json()["assets"] == {}


def test_api_composition_synthetique_et_erreur(client):
    europe = b"Name,Country,Weight\nA,France,60\nB,Germany,40\n"
    body = _post(client, europe, "ETF PEA S&P 500 fictif").json()
    assert body["substitute"] is True
    assert body["template"]["key"] == "sp-500"
    swap = _post(client, _ishares_swap_xml(), "Mon ETF").json()
    assert (swap["substitute"], swap["template"]["key"]) == (True, "msci-world")
    assert swap["fund"] == {
        "name": "iShares Fictif Monde Swap PEA UCITS ETF",
        "isin": None,
        "currency": None,
    }
    res = _post(client, b"Name,Sector\nA,Tech\n")
    assert res.status_code == 422
    assert "Colonnes introuvables" in res.json()["detail"]


def test_api_composition_regroupe_les_petits_pays(client, monkeypatch):
    from app.api import geo as geo_api

    monkeypatch.setattr(geo_api, "MAX_PAYS_FICHIER", 2)
    data = b"Name,Country,Weight\nA,France,50\nB,Italy,30\nC,Spain,15\nD,Japan,5\n"
    parts = _post(client, data).json()["parts"]
    assert parts == [
        {"country": "FR", "weight": "50.00"},
        {"country": "IT", "weight": "30.00"},
        {"country": "ZZ", "weight": "20.00"},
    ]


def test_csv_de_neuf_mille_lignes():
    """Un indice mondial a environ 9 000 lignes ; un relevé d'opérations reste limité à 5 000."""
    texte = "Nom;Pays;Poids\n" + "Société fictive;France;0,01\n" * 9_000
    assert parse_composition(texte.encode()).countries == {"FR": Decimal("100")}
    with pytest.raises(csv_generique.CsvError, match="5000 au plus"):
        csv_generique.read_rows(texte)
    with pytest.raises(CompositionError, match="20000 au plus"):
        parse_composition(("Nom;Pays;Poids\n" + "X;France;0,01\n" * 20_100).encode())
