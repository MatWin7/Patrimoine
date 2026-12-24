"""Logo d'une action cherché par son ISIN (D-194), seulement si l'utilisateur l'a accepté.

Deux temps : Wikidata, la base de faits de Wikipédia, dit quel fichier est le logo de la société
qui porte cet ISIN ; l'image vient ensuite de Wikimedia Commons, déjà réduite en PNG ou en JPEG.
Partent les ISIN, puis le nom public de chaque image. Jamais un compte, un montant ni une quantité.
"""

import hashlib
import re
import urllib.parse

import httpx2

from app.providers import ProviderError, Unreachable, get_image, get_json

QUERY_URL = "https://query.wikidata.org/sparql"
FILE_BASE = "https://upload.wikimedia.org/wikipedia/commons/"
FILE_PATH = "/wiki/Special:FilePath/"
ISIN = r"[A-Z]{2}[A-Z0-9]{9}[0-9]"
WIDTH = 250  # une des largeurs que Wikimedia garde prêtes
BATCH = 50
# P946 : ISIN ; P154 : logo ; P580 et P582 : début et fin d'usage. Un logo abandonné est écarté.
QUERY = """SELECT ?isin ?logo ?rank ?start WHERE {
  VALUES ?isin { %s }
  ?company wdt:P946 ?isin ; p:P154 ?use .
  ?use ps:P154 ?logo ; wikibase:rank ?rank .
  FILTER(?rank != wikibase:DeprecatedRank)
  FILTER NOT EXISTS { ?use pq:P582 ?end }
  OPTIONAL { ?use pq:P580 ?start }
}"""


def get_logo_files(client: httpx2.Client, isins: list[str]) -> dict[str, str]:
    """{ISIN: nom du fichier du logo} ; un ISIN sans société ou sans logo connu est absent."""
    if any(not re.fullmatch(ISIN, isin) for isin in isins):  # part dans le texte de la requête
        raise ProviderError("ISIN invalide")
    found: dict[str, tuple] = {}
    for start in range(0, len(isins), BATCH):
        values = " ".join(f'"{isin}"' for isin in isins[start : start + BATCH])
        data = get_json(client, QUERY_URL, params={"format": "json", "query": QUERY % values})
        try:
            for row in data["results"]["bindings"]:
                isin, name = row["isin"]["value"], _file_name(row["logo"]["value"])
                if not name or isin not in isins:
                    continue
                # Logo préféré par Wikidata, puis pas la version blanche (faite pour un fond
                # foncé), puis le plus récent.
                score = (
                    row["rank"]["value"].endswith("#PreferredRank"),
                    "white" not in name.lower(),
                    str(row.get("start", {}).get("value", "")),
                    name,
                )
                found[isin] = max(found.get(isin, score), score)
        except (KeyError, TypeError, AttributeError) as err:
            raise ProviderError("réponse Wikidata inattendue") from err
    return {isin: score[-1] for isin, score in found.items()}


def _file_name(url: object) -> str | None:
    if not isinstance(url, str) or FILE_PATH not in url:
        return None
    name = urllib.parse.unquote(url.split(FILE_PATH, 1)[1]).replace(" ", "_")
    ok = 4 < len(name) <= 200 and not re.search(r"[/\\?#%\x00-\x1f\ud800-\udfff]", name)
    return name if ok and re.search(r"(?i)\.(svg|png|jpe?g)$", name) else None


def get_logo(client: httpx2.Client, name: str, limit: int) -> bytes:
    """Image réduite. Wikimedia range un fichier d'après l'empreinte MD5 de son nom."""
    digest, quoted = hashlib.md5(name.encode()).hexdigest(), urllib.parse.quote(name)
    folder = f"{digest[0]}/{digest[:2]}/{quoted}"
    drawing = name.lower().endswith(".svg")
    small = f"{FILE_BASE}thumb/{folder}/{WIDTH}px-{quoted}" + (".png" if drawing else "")
    try:
        return get_image(client, small, limit)
    except Unreachable:
        raise
    except ProviderError:
        if drawing:
            raise
        return get_image(client, FILE_BASE + folder, limit)  # déjà plus petite que WIDTH
