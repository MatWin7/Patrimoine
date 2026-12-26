"""Contraste des textes et des boutons, d'après les jetons de web/styles.css (D-199).

La norme d'accessibilité WCAG AA demande un rapport d'au moins 4,5 entre un texte et son fond.
"""

import re
from pathlib import Path

import pytest

CSS = (Path(__file__).parent.parent / "web" / "styles.css").read_text(encoding="utf-8")


def _tokens(selector: str) -> dict[str, str]:
    block = CSS.split(f"\n{selector} {{", 1)[1].split("\n}", 1)[0]
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", block))


CLAIR = _tokens(":root")
THEMES = {"clair": CLAIR, "sombre": CLAIR | _tokens(':root[data-theme="dark"]')}


def _rgb(theme: dict[str, str], value: str) -> list[float]:
    if var := re.fullmatch(r"var\((--[\w-]+)\)", value):
        return _rgb(theme, theme[var[1]])
    if mix := re.fullmatch(r"color-mix\(in srgb, (\S+) (\d+)%, (\S+)\)", value):
        part = int(mix[2]) / 100
        pairs = zip(_rgb(theme, mix[1]), _rgb(theme, mix[3]), strict=True)
        return [a * part + b * (1 - part) for a, b in pairs]
    return [int(value[i : i + 2], 16) / 255 for i in (1, 3, 5)]


def _light(rgb: list[float]) -> float:
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


@pytest.mark.parametrize("name", THEMES)
@pytest.mark.parametrize(
    ("text", "background"),
    [
        *(
            (t, s)
            for t in ("--text", "--text-2", "--text-3")
            for s in ("--surface", "--surface-2", "--floating")
        ),
        *((t, "--bg") for t in ("--text", "--text-2", "--text-3", "--accent")),
        *(
            (t, s)
            for t in ("--accent", "--ok", "--ko", "--warn")
            for s in ("--surface", "--floating")
        ),
        ("--on-accent", "--accent-fill"),
        ("--on-accent", "--accent-hover"),
        ("--on-accent", "--ko-fill"),
        ("--on-accent", "--ko-hover"),
        ("--accent", "--accent-soft"),
        ("--accent", "--accent-soft-hover"),
        ("--on-inverse", "--inverse"),
        ("--ok", "--ok-soft"),
        ("--ko", "--ko-soft"),
    ],
)
def test_texte_lisible(name, text, background):
    theme = THEMES[name]
    lights = sorted(_light(_rgb(theme, f"var({t})")) for t in (text, background))
    ratio = (lights[1] + 0.05) / (lights[0] + 0.05)
    assert ratio >= 4.5, f"{text} sur {background}, thème {name} : {ratio:.2f}"
