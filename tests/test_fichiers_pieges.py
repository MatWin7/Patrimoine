"""Fichiers et réponses hostiles (D-184) : refusés vite et sans remplir la mémoire. Tout est FICTIF.

Chaque lecture tourne dans un processus à part, mémoire et durée bornées : un défaut revenu ferait
échouer le test au lieu de bloquer toute la suite.
"""

import io
import subprocess
import sys
import zipfile

import pytest

from app.importers import composition, csv_generique
from app.importers.composition import CompositionError, parse_composition, read_table

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
ENTETE = (
    '<row><c t="inlineStr"><is><t>Pays</t></is></c><c t="inlineStr"><is><t>Poids</t></is></c></row>'
)
FRANCE = '<row><c t="inlineStr"><is><t>France</t></is></c><c><v>100</v></c></row>'

LECTEUR = """
import sys
try:
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (3 * 2**30, 3 * 2**30))
except (ImportError, ValueError, OSError):
    pass  # Windows, macOS : la durée seule est bornée
from app.importers.composition import CompositionError, parse_composition
try:
    print("lu", parse_composition(sys.stdin.buffer.read()).countries)
except CompositionError as err:
    print("refus", err)
"""


def lire(data: bytes, secondes: int = 40) -> str:
    """« lu {...} » ou « refus ... » ; échoue si la lecture plante, déborde ou s'éternise."""
    res = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", LECTEUR],
        input=data,
        capture_output=True,
        timeout=secondes,
    )
    assert res.returncode == 0, res.stderr.decode("utf-8", "replace")[-800:]
    return res.stdout.decode("utf-8").strip()


def classeur(lignes: str, partagees: str | None = None, compression=zipfile.ZIP_DEFLATED) -> bytes:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", compression) as archive:
        if partagees is not None:
            archive.writestr("xl/sharedStrings.xml", f'<sst xmlns="{MAIN}">{partagees}</sst>')
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{MAIN}"><sheetData>{lignes}</sheetData></worksheet>',
        )
    return tampon.getvalue()


def test_classeur_ordinaire_lu():
    assert lire(classeur(ENTETE + FRANCE)).startswith("lu {'FR': Decimal('100")


def test_nombre_demesure_au_dessus_de_l_en_tete():
    piege = "<row><c><v>1e999999999</v></c></row>"
    assert lire(classeur(piege + ENTETE + FRANCE)).startswith("lu {'FR'")


def test_reference_de_cellule_demesuree():
    piege = f'<row><c r="{"Z" * 500_000}1"><v>1</v></c><c r="1"><v>1</v></c></row>'
    assert lire(classeur(piege + ENTETE + FRANCE)).startswith("lu {'FR'")


def test_chaine_partagee_enorme_citee_par_chaque_ligne():
    partagees = f"<si><t> {'é' * 4_000_000}</t></si>"
    lignes = '<row><c t="s"><v>0</v></c></row>' * 15_000
    assert lire(classeur(ENTETE + FRANCE + lignes, partagees)).startswith("lu {'FR'")


def test_index_de_chaine_partagee_illisible():
    piege = '<row><c t="s"><v>x</v></c></row>'
    assert lire(classeur(piege + ENTETE + FRANCE, "<si><t>a</t></si>")).startswith("lu {'FR'")


@pytest.mark.parametrize(
    "lignes",
    [
        "<row/>" * 3_000_000,  # vides, très nombreuses
        '<row a="1"><c b="2"/></row>' * 1_500_000,
    ],
    ids=["vides", "attributs"],
)
def test_xml_aux_balises_innombrables(lignes):
    assert "trop de cellules" in lire(classeur(lignes))


def test_lignes_imbriquees_parcourues_une_fois():
    imbriquees = "<row><c>" * 200_000 + "</c></row>" * 200_000
    assert lire(classeur(imbriquees + ENTETE + FRANCE)).startswith("lu {'FR'")


def classeur_2003(corps: str) -> bytes:
    ns = "urn:schemas-microsoft-com:office:spreadsheet"
    return (
        f'<Workbook xmlns="{ns}" xmlns:ss="{ns}"><Worksheet><Table>{corps}</Table></Worksheet>'
        "</Workbook>"
    ).encode()


def test_adresse_d_espace_de_noms_demesuree():
    """Recopiée devant chaque balise : 1 Ko de fichier remplissait des gigaoctets."""
    piege = f'<a:b xmlns:a="{"x" * 5_000_000}">{"<a:b/>" * 3000}</a:b>'
    assert lire(classeur(ENTETE + FRANCE + piege)).startswith("refus")


@pytest.mark.parametrize("par_balise, balises", [(5_000_000, 1), (50_000, 100)])
def test_attributs_innombrables(par_balise, balises):
    balise = "<row " + " ".join(f'a{i:x}=""' for i in range(par_balise)) + "/>"
    assert lire(classeur(balise * balises), 20).startswith("refus")


def test_classeur_excel_2003_imbrique():
    corps = "<Row><Cell>" * 200_000 + "</Cell></Row>" * 200_000
    assert lire(classeur_2003(corps)).startswith("refus")


def test_index_de_colonne_illisible_dans_un_classeur_2003():
    cellule = '<Cell ss:Index="{}"><Data>1</Data></Cell>'
    corps = f"<Row>{cellule.format('9' * 5000)}{cellule.format('²')}</Row>"
    assert lire(classeur_2003(corps)).startswith("refus")


@pytest.mark.parametrize("compression", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_compression_inhabituelle_refusee(compression):
    with pytest.raises(CompositionError, match="illisible"):
        read_table(classeur(ENTETE + FRANCE, compression=compression))


def test_taille_annoncee_fausse():
    """L'archive annonce 1 000 octets pour une feuille qui en déploie 300 millions."""
    vraie = b" " * 300_000_000
    data = bytearray(classeur(FRANCE))
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        archive.writestr("xl/worksheets/sheet1.xml", vraie)
    data = tampon.getvalue().replace(len(vraie).to_bytes(4, "little"), (1000).to_bytes(4, "little"))
    assert lire(data).startswith("refus")


def test_lecture_par_petits_morceaux(monkeypatch):
    """La mémoire suit ce qui est vraiment décompressé, jamais la taille annoncée."""
    demandes = []
    lire_ = zipfile.ZipExtFile.read

    def espion(self, n=-1):
        demandes.append(n)
        return lire_(self, n)

    monkeypatch.setattr(zipfile.ZipExtFile, "read", espion)
    parse_composition(classeur(ENTETE + FRANCE))
    assert demandes and all(0 < n <= composition.READ_CHUNK for n in demandes)


# --- CSV -----------------------------------------------------------------------------------------


def test_csv_relu_une_seule_fois():
    """Premier séparateur après l'échantillon : ni boucle sans fin, ni échec."""
    texte = "x" * 5000 + ",y\n"
    assert csv_generique.read_rows(texte)[0][0].startswith("x")


def test_csv_entierement_entre_guillemets_toujours_lu():
    texte = '"date;type;montant"\n"01/02/2025;versement;10"\n'
    assert csv_generique.read_rows(texte) == [
        ["date", "type", "montant"],
        ["01/02/2025", "versement", "10"],
    ]


def test_csv_aux_fins_de_ligne_d_ancien_mac():
    attendu = [["Pays", "Poids"], ["France", "100"]]
    assert csv_generique.read_rows("Pays;Poids\rFrance;100\r") == attendu


def test_csv_cellule_enorme_refusee_avec_un_message():
    with pytest.raises(csv_generique.CsvError, match="cellule"):
        csv_generique.read_rows("a;b\n" + "x" * 200_000 + ";1\n")


def test_csv_trop_long_arrete_a_la_limite():
    with pytest.raises(csv_generique.CsvError, match="trop de lignes"):
        csv_generique.read_rows("a;b\n" * (csv_generique.MAX_ROWS + 5))
