"""Import d'opérations depuis un classeur Excel (D-195). Données FICTIVES."""

import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.importers.composition import CompositionError, spreadsheet_text
from app.importers.csv_generique import read_rows
from app.main import app

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
STYLES = (
    f'<styleSheet xmlns="{MAIN}"><numFmts count="2">'
    '<numFmt numFmtId="164" formatCode="dd/mm/yyyy"/>'
    '<numFmt numFmtId="165" formatCode="[Red]#,##0.00 &quot;dollars&quot;"/></numFmts>'
    '<cellXfs><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="164"/><xf numFmtId="165"/>'
    "</cellXfs></styleSheet>"
)


def classeur(*lignes: str, proprietes: str = "") -> bytes:
    tampon = io.BytesIO()
    corps = "".join(f"<row>{ligne}</row>" for ligne in lignes)
    rels = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{MAIN}" xmlns:r="{rels}">{proprietes}<sheets>'
            '<sheet name="Feuille" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml" Type="x"/></Relationships>',
        )
        archive.writestr("xl/styles.xml", STYLES)
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{MAIN}"><sheetData>{corps}</sheetData></worksheet>',
        )
    return tampon.getvalue()


def texte(valeur: str) -> str:
    return f'<c t="inlineStr"><is><t>{valeur}</t></is></c>'


def nombre(valeur: str, style: int = 0) -> str:
    return f'<c s="{style}"><v>{valeur}</v></c>'


ENTETE = "".join(map(texte, ["Date", "Type", "Montant", "Note"]))


def test_dates_et_nombres_comme_dans_excel():
    # 45659 = 02/01/2025 ; le format « dollars » contient un d, mais entre guillemets.
    lignes = spreadsheet_text(
        classeur(
            ENTETE,
            nombre("45659", 1) + texte("Versement") + nombre("0.30000000000000004", 3),
            nombre("45659.604", 2) + texte("Versement") + nombre("1.5E-2") + texte("a\tb"),
        )
    ).splitlines()
    assert lignes == [
        "Date\tType\tMontant\tNote",
        "2025-01-02\tVersement\t0.3\t",
        "2025-01-02 14:29:46\tVersement\t0.015\ta b",
    ]


def test_calendrier_1904_des_anciens_mac():
    donnees = classeur(nombre("44197", 1), proprietes='<workbookPr date1904="1"/>')
    assert spreadsheet_text(donnees) == "2025-01-02\n"


def test_fichiers_refuses_avec_un_conseil():
    with pytest.raises(CompositionError, match="Enregistre-le en CSV"):
        spreadsheet_text(b"PK\x03\x04 abime")
    with pytest.raises(CompositionError, match="enregistre-le en .xlsx ou en CSV"):
        spreadsheet_text(b"\xd0\xcf\x11\xe0 ancien format")


def test_un_classeur_s_importe_comme_un_csv(db_file):
    donnees = classeur(ENTETE, nombre("45659", 1) + texte("Versement") + nombre("1000.5"))
    with TestClient(app) as client:
        pea = client.post("/api/accounts", json={"name": "PEA fictif", "kind": "pea"}).json()
        res = client.post("/api/import/excel", content=donnees)
        assert res.status_code == 200, res.text
        body = {"account_id": pea["id"], "text": res.json()["text"]}
        [ligne] = client.post("/api/import/preview", json=body).json()["rows"]
        assert (ligne["status"], ligne["op_date"], ligne["amount"]) == (
            "ok",
            "2025-01-02",
            "1000.5",
        )
        trop = client.post("/api/import/excel", content=b"x" * 2_000_001)
        assert trop.status_code == 413 and "2 Mo" in trop.json()["detail"]


def test_petit_classeur_au_texte_demesure(monkeypatch):
    """Un long texte répété tient en peu d'octets : arrêt à la limite, pas après tout."""
    ecrites = []

    class Ligne(list):
        def __iter__(self):
            ecrites.append(1)
            return super().__iter__()

    lignes = [Ligne(["x" * 500] * 10) for _ in range(1000)]
    monkeypatch.setattr("app.importers.composition.read_xlsx", lambda *a, **k: lignes)
    assert spreadsheet_text(b"PK\x03\x04", limit=20_000) is None
    assert len(ecrites) == 4


def test_virgule_dans_les_noms_et_cases_vides():
    """La virgule d'un nom n'est pas prise pour le séparateur, même avec des fins de ligne vides."""
    entete = "".join(map(texte, ["Date", "Type", "Nom", "Quantité", "Prix", "Frais", "Note"]))
    achat = nombre("45659", 1) + texte("Achat") + texte("Fonds fictif, Monde") + nombre("1")
    lignes = [entete] + [achat + nombre("1.5") + (nombre("1") if i % 3 else "") for i in range(27)]
    lues = read_rows(spreadsheet_text(classeur(*lignes)))
    assert lues[0][:3] == ["Date", "Type", "Nom"]
    assert {len(ligne) for ligne in lues} == {7}
    assert lues[1][2] == "Fonds fictif, Monde"
