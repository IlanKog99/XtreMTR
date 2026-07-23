"""Discover .theme files and build a stylesheet from style.qss."""

import configparser
from dataclasses import dataclass
from pathlib import Path
from string import Template

REQUIRED_KEYS = (
    "window_bg", "view_bg", "headerbar_bg", "raised_bg", "alt_row", "border",
    "text", "text_dim", "accent", "accent_hover", "accent_text",
    "destructive", "warning", "success",
)

# Adwaita Dark, duplicated here so a partial user theme still renders.
FALLBACK = {
    "window_bg": "#242424", "view_bg": "#1e1e1e", "headerbar_bg": "#303030",
    "raised_bg": "#2a2a2a", "alt_row": "#262626", "border": "#3d3d3d",
    "text": "#ffffff", "text_dim": "#b0b0b0", "accent": "#3584e4",
    "accent_hover": "#4a90e2", "accent_text": "#ffffff",
    "destructive": "#c01c28", "warning": "#f6d32d", "success": "#33d17a",
}

# Colour that means something, as opposed to colour that decorates. A theme may not
# override these: Dracula set warning to an olive #a7b508 and success to #50fa7b, so
# "slightly lossy" and "recovering" were both green and the reader could not tell a
# severity from a direction. Two sets only, and only because a hue legible on #181825
# is not legible on #ffffff - every dark theme gets the same three, every light theme
# the same three. Contrast against each theme's table is enforced by test_theme.py.
SEMANTIC = {
    "dark":  {"warn": "#e5a50a", "bad": "#ff8a80", "good": "#4ade80"},
    "light": {"warn": "#8f5d00", "bad": "#c01c28", "good": "#15803d"},
}

DEFAULT_KEY = "adwaita-dark"
_BUNDLED = Path(__file__).parent / "themes"
_QSS_PATH = Path(__file__).parent / "style.qss"


@dataclass(frozen=True)
class Theme:
    key: str
    name: str
    variant: str
    colors: dict

    @property
    def semantic(self) -> dict:
        """warn / bad / good - fixed per variant, never themed. See SEMANTIC."""
        return SEMANTIC.get(self.variant, SEMANTIC["dark"])


def _read_theme(path: Path) -> Theme | None:
    # interpolation=None: a bare "%" in a colour value is nonsense, not a
    # format string, and BasicInterpolation raises on it. Same rule as
    # settings.py - a malformed data file is skipped, never fatal.
    parser = configparser.ConfigParser(interpolation=None)
    try:
        if not parser.read(path, encoding="utf-8"):
            return None
    except (configparser.Error, OSError, UnicodeDecodeError):
        return None
    if not parser.has_section("Colors"):
        return None
    colors = dict(FALLBACK)
    for key, value in parser["Colors"].items():
        if key in REQUIRED_KEYS:
            colors[key] = value.strip()
    return Theme(
        key=path.stem,
        name=parser.get("Theme", "Name", fallback=path.stem),
        variant=parser.get("Theme", "Variant", fallback="dark"),
        colors=colors,
    )


def discover() -> dict[str, Theme]:
    """Only ever xtremtr/themes/ - drop a .theme file in there and it appears.
    glob() yields nothing for a missing or unreadable directory, so there is nothing
    to guard against here; per-file damage is _read_theme's problem."""
    themes = (_read_theme(path) for path in sorted(_BUNDLED.glob("*.theme")))
    return {theme.key: theme for theme in themes if theme is not None}


def get(key: str) -> Theme:
    found = discover()
    if key in found:
        return found[key]
    if DEFAULT_KEY in found:
        return found[DEFAULT_KEY]
    return Theme(key=DEFAULT_KEY, name="Adwaita Dark", variant="dark", colors=dict(FALLBACK))


def build_qss(theme: Theme) -> str:
    """Substitute the theme's colours into style.qss. Uses $name, not {name},
    because QSS is full of braces."""
    template = Template(_QSS_PATH.read_text(encoding="utf-8"))
    return template.safe_substitute(theme.colors)
