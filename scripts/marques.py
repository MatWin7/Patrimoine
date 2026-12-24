"""Fabrique les logos livrés avec l'app (D-193). Outil de développement, jamais lancé par l'app.

    uv run --with pillow python scripts/marques.py          # images manquantes, SOURCES.md
    uv run --with pillow python scripts/marques.py LVMH     # refait l'image d'une marque

`app/marques/marques.json` se remplit à la main, une marque par entrée :
- `name`, `file` : nom affiché et fichier PNG à fabriquer ;
- `isins`, `tickers` (Yahoo) : codes d'une action ;
- `funds` : mots du nom d'un fonds ; `accounts` : mots d'un établissement ;
- `commons` : nom du fichier sur Wikimedia Commons ;
- `crop` : zone gardée [gauche, haut, droite, bas], de 0 à 1, quand le logo complet serait
  illisible dans un rond de 22 px (le symbole sans le nom).
`licence` et `author` sont relus sur Commons. N'ajouter qu'un logo du domaine public ou sous licence
Creative Commons, et regarder l'image obtenue : le même nom désigne parfois tout autre chose.
"""

import io
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image

FOLDER = Path(__file__).resolve().parent.parent / "app" / "marques"
API = "https://commons.wikimedia.org/w/api.php?"
PAGE = "https://commons.wikimedia.org/wiki/File:"
AGENT = {"User-Agent": "marques-logos/1.0 (outil de developpement)"}
SIDE = 96
FREE = ("Public domain", "CC0", "CC BY", "Apache License 2.0")


def get(url: str) -> bytes:
    for _ in range(20):
        try:
            with urllib.request.urlopen(
                urllib.request.Request(url, headers=AGENT), timeout=60
            ) as r:
                return r.read()
        except urllib.error.HTTPError as err:
            if err.code != 429:
                raise
            time.sleep(int(err.headers.get("retry-after") or 30) + 1)  # Commons limite le débit
    raise SystemExit("Commons limite le débit : relance plus tard, le travail fait est gardé.")


def describe(title: str) -> dict:
    query = {
        "action": "query", "format": "json", "formatversion": 2, "prop": "imageinfo",
        "iiprop": "url|extmetadata", "iiurlwidth": 500, "titles": f"File:{title}",
        "iiextmetadatafilter": "LicenseShortName|Artist",
    }  # fmt: skip
    info = json.loads(get(API + urllib.parse.urlencode(query)))["query"]["pages"][0]
    info = info["imageinfo"][0]
    meta = {k: v["value"] for k, v in info["extmetadata"].items()}
    return {
        "url": info.get("thumburl") or info["url"],
        "licence": meta["LicenseShortName"],
        "author": re.sub(r"<[^>]+>", "", meta.get("Artist", "")).strip(),
    }


def square(data: bytes, crop: list[float] | None) -> bytes:
    """Logo rogné à son contenu, aussi grand que possible dans le rond où il s'affiche."""
    image = Image.open(io.BytesIO(data)).convert("RGBA")
    if crop:
        (w, h), (left, top, right, bottom) = image.size, crop
        image = image.crop((round(left * w), round(top * h), round(right * w), round(bottom * h)))
    image = image.crop(image.getchannel("A").getbbox())
    w, h = image.size
    alpha = image.resize((60, max(1, round(60 * h / w)))).getchannel("A")
    ink = [
        (x - alpha.width / 2 + 0.5, y - alpha.height / 2 + 0.5)
        for y in range(alpha.height)
        for x in range(alpha.width)
        if alpha.getpixel((x, y)) > 60
    ]
    radius = max((x * x + y * y) ** 0.5 for x, y in ink) * w / 60
    # Un carré plein remplit le rond, coins coupés ; les autres y tiennent en entier.
    solid = 0.8 < w / h < 1.25 and len(ink) > 0.93 * alpha.width * alpha.height
    scale = SIDE / max(w, h) * 0.9 if solid else SIDE * 0.48 / radius
    image = image.resize(
        (max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS
    )
    out = Image.new("RGBA", (SIDE, SIDE), (255, 255, 255, 0))
    out.paste(image, ((SIDE - image.width) // 2, (SIDE - image.height) // 2))
    buffer = io.BytesIO()
    out.quantize(64, method=Image.Quantize.FASTOCTREE).save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def sources(brands: list[dict]) -> str:
    lines = [
        "# Logos livrés avec Patrimoine",
        "",
        "Images de Wikimedia Commons, réduites à 96 px et parfois rognées à leur symbole.",
        "Chaque logo reste la marque de son propriétaire ; il sert seulement à reconnaître",
        "un titre ou un compte. Les images sous licence CC BY-SA gardent cette licence une fois",
        "réduites.",
        "",
        "Fichier fabriqué par `scripts/marques.py`.",
        "",
        "| Marque | Fichier | Source | Licence | Auteur |",
        "| --- | --- | --- | --- | --- |",
    ]
    for b in brands:
        title = b.get("commons")
        link = f"[{title}]({PAGE}{urllib.parse.quote(title.replace(' ', '_'))})" if title else "–"
        cells = b["name"], f"`{b['file']}`", link, b["licence"], b.get("author") or "–"
        lines.append(f"| {' | '.join(c.replace('|', '/') for c in cells)} |")
    return "\n".join(lines) + "\n"


def save(brands: list[dict]) -> None:
    body = ",\n".join(json.dumps(b, ensure_ascii=False) for b in brands)
    (FOLDER / "marques.json").write_text(f"[\n{body}\n]\n", encoding="utf-8")


def main(only: list[str]) -> None:
    brands = json.loads((FOLDER / "marques.json").read_text(encoding="utf-8"))
    for b in brands:
        target = FOLDER / b["file"]
        done = target.exists() and b.get("licence")
        if "commons" not in b or (done and b["name"] not in only):
            continue
        found = describe(b["commons"])
        if not found["licence"].startswith(FREE):
            raise SystemExit(f"{b['name']} : licence {found['licence']}, pas livrable.")
        target.write_bytes(square(get(found["url"]), b.get("crop")))
        b["licence"] = found["licence"]
        if found["licence"] not in ("Public domain", "CC0"):
            b["author"] = found["author"]
        save(brands)  # à chaque marque : une coupure ne perd rien
        print(b["name"], target.stat().st_size, "octets")
    save(brands)
    (FOLDER / "SOURCES.md").write_text(sources(brands), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
