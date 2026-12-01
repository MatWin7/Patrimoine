"""Fabrique le fond de carte de l'exposition géographique (D-156), une fois, hors de l'app.

Entrées (copies locales, passées en argument, jamais téléchargées par l'app) :
- countries-110m.json du paquet npm world-atlas 2.0.2 (licence ISC, données Natural Earth,
  domaine public) ;
- codes.json et langs/fr.json du paquet npm i18n-iso-countries (licence MIT).

Sorties : web/vendor/monde.json (un tracé SVG par code pays, projection Equal Earth) et
app/pays.py (noms français des pays). Usage :
    python scripts/carte_du_monde.py countries-110m.json codes.json fr.json
"""

import json
import math
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
LARGEUR = 1000.0
# Territoires sans code numérique ISO dans world-atlas : rattachés à un code alpha-2.
SANS_CODE = {"N. Cyprus": "CY", "Somaliland": "SO", "Kosovo": "XK"}
# Equal Earth (Šavrič, Patterson, Jenny 2018).
A1, A2, A3, A4 = 1.340264, -0.081106, 0.000893, 0.003796
M = math.sqrt(3) / 2


def equal_earth(lon: float, lat: float) -> tuple[float, float]:
    lam, phi = math.radians(lon), math.radians(lat)
    theta = math.asin(M * math.sin(phi))
    t2 = theta * theta
    t6 = t2 * t2 * t2
    x = lam * math.cos(theta) / (M * (A1 + 3 * A2 * t2 + t6 * (7 * A3 + 9 * A4 * t2)))
    y = theta * (A1 + A2 * t2 + t6 * (A3 + A4 * t2))
    return x, y


def main(topo_file: str, codes_file: str, fr_file: str) -> None:
    topo = json.loads(Path(topo_file).read_text(encoding="utf-8"))
    sx, sy = topo["transform"]["scale"]
    tx, ty = topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        x = y = 0
        points = []
        for dx, dy in arc:
            x += dx
            y += dy
            points.append((x * sx + tx, y * sy + ty))
        arcs.append(points)
    numeric = {n: a2 for a2, _a3, n, _ in json.loads(Path(codes_file).read_text(encoding="utf-8"))}

    xmax, _ = equal_earth(180, 0)
    _, ymax = equal_earth(0, 90)
    _, ybas = equal_earth(0, -58)  # Antarctique retirée : la carte s'arrête vers -58°
    k = LARGEUR / (2 * xmax)
    hauteur = (ymax - ybas) * k

    def ring(indexes: list[int]) -> list[tuple[float, float]]:
        out: list[tuple[float, float]] = []
        for i in indexes:
            pts = arcs[i] if i >= 0 else arcs[~i][::-1]
            out.extend(pts if not out else pts[1:])
        # Anneau qui franchit l'antiméridien (Russie, Fidji) : tout du même côté, puis borné.
        if any(abs(a[0] - b[0]) > 180 for a, b in zip(out, out[1:], strict=False)):
            east = sum(1 for p in out if p[0] > 0) >= len(out) / 2
            decale = 360 if east else -360
            out = [(lon + decale if (lon < 0) == east else lon, lat) for lon, lat in out]
            out = [(max(-180.0, min(180.0, lon)), lat) for lon, lat in out]
        return out

    def path(rings: list[list[int]]) -> str:
        parts = []
        for r in rings:
            pts = []
            for lon, lat in ring(r):
                x, y = equal_earth(lon, lat)
                pts.append((round((x + xmax) * k, 1), round((ymax - y) * k, 1)))
            dedup = [p for i, p in enumerate(pts) if i == 0 or p != pts[i - 1]]
            if len(dedup) < 3:
                continue
            parts.append("M" + "L".join(f"{x:g},{y:g}" for x, y in dedup) + "Z")
        return "".join(parts)

    pays: dict[str, str] = {}
    for g in topo["objects"]["countries"]["geometries"]:
        code = numeric.get(g.get("id")) or SANS_CODE.get(g["properties"]["name"])
        if code is None or code == "AQ" or g["type"] not in ("Polygon", "MultiPolygon"):
            continue
        polys = [g["arcs"]] if g["type"] == "Polygon" else g["arcs"]
        d = "".join(path(p) for p in polys)
        pays[code] = pays.get(code, "") + d
    carte = {
        "source": "Natural Earth (domaine public), world-atlas 2.0.2 (ISC), Equal Earth",
        "largeur": LARGEUR,
        "hauteur": round(hauteur, 1),
        "pays": dict(sorted(pays.items())),
    }
    (RACINE / "web" / "vendor" / "monde.json").write_text(
        json.dumps(carte, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )

    noms = json.loads(Path(fr_file).read_text(encoding="utf-8"))["countries"]
    noms = {c: (n[0] if isinstance(n, list) else n) for c, n in noms.items()}
    noms.update({"XK": "Kosovo", "US": "États-Unis", "CZ": "Tchéquie"})  # noms courts
    lignes = "\n".join(f"    {c!r}: {n!r}," for c, n in sorted(noms.items()) if c != "AQ")
    (RACINE / "app" / "pays.py").write_text(
        '"""Noms français des pays, par code ISO 3166-1 alpha-2 (D-156).\n\n'
        "Fichier fabriqué par scripts/carte_du_monde.py d'après i18n-iso-countries (licence\n"
        'MIT) : ne pas modifier à la main."""\n\n'
        f"NOMS = {{\n{lignes}\n}}\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main(*sys.argv[1:4])
