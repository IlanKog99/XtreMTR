"""Theme tests. Run: python3 -m xtremtr.test_theme [name-filter]"""

import sys

from .test_engine import run_tests

# WCAG relative-luminance / contrast-ratio formulas (stdlib only, no colour
# libraries). Shared by every contrast test below.


def _luminance(hex_colour):
    parts = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    parts = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
             for c in parts]
    return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]


def _contrast(fg, bg):
    a, b = _luminance(fg), _luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def test_theme_discovers_all_six_bundled_themes():
    from .theme import discover
    found = discover()
    for key in ("adwaita-dark", "adwaita-light", "nord", "dracula",
                "catppuccin-mocha", "solarized-dark"):
        assert key in found, sorted(found)
    assert found["adwaita-dark"].name == "Adwaita Dark"
    assert found["adwaita-light"].variant == "light"


def test_theme_every_bundled_theme_defines_every_key():
    from .theme import REQUIRED_KEYS, discover
    assert len(REQUIRED_KEYS) == 14, REQUIRED_KEYS
    for key, theme in discover().items():
        missing = [k for k in REQUIRED_KEYS if k not in theme.colors]
        assert not missing, f"{key} is missing {missing}"
        for name, value in theme.colors.items():
            assert value.startswith("#") and len(value) == 7, f"{key}.{name} = {value}"


def test_theme_qss_has_no_unsubstituted_placeholders():
    from .theme import build_qss, discover
    for key, theme in discover().items():
        qss = build_qss(theme)
        assert "$" not in qss, f"{key} left a placeholder in the stylesheet"
        assert theme.colors["accent"] in qss, key
        assert "QTableView" in qss


def test_theme_missing_key_falls_back_instead_of_crashing():
    import tempfile
    from pathlib import Path
    from .theme import FALLBACK, _read_theme
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "sparse.theme"
        p.write_text("[Theme]\nName = Sparse\n\n[Colors]\naccent = #ff0000\n")
        theme = _read_theme(p)
    assert theme is not None
    assert theme.colors["accent"] == "#ff0000"
    assert theme.colors["window_bg"] == FALLBACK["window_bg"]


def test_theme_malformed_file_is_skipped_not_fatal():
    import tempfile
    from pathlib import Path
    from .theme import _read_theme
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "broken.theme"
        p.write_text("][ not ini at all")
        assert _read_theme(p) is None


def test_theme_get_falls_back_to_adwaita_dark():
    from .theme import get
    assert get("nord").key == "nord"
    assert get("no-such-theme").key == "adwaita-dark"


def test_theme_outside_the_program_folder_is_ignored():
    # Themes used to be discoverable from %APPDATA%\XtreMTR\themes as well. One
    # folder now means one folder: a .theme dropped anywhere else does not appear.
    import os
    import tempfile
    from pathlib import Path
    from . import theme as theme_module
    with tempfile.TemporaryDirectory() as d:
        # Both spellings: the old config_dir() used "XtreMTR" on Windows and
        # "xtremtr" on Linux. On a case-insensitive filesystem they are one dir.
        for name in ("XtreMTR", "xtremtr"):
            outside = Path(d) / name / "themes"
            outside.mkdir(parents=True, exist_ok=True)
            (outside / "smuggled.theme").write_text(
                "[Theme]\nName = Smuggled\n[Colors]\ntext = #ff0000\n", encoding="utf-8")
        saved = {k: os.environ.get(k) for k in ("APPDATA", "XDG_CONFIG_HOME")}
        os.environ["APPDATA"] = os.environ["XDG_CONFIG_HOME"] = d
        try:
            found = theme_module.discover()
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    assert "smuggled" not in found, sorted(found)
    assert "adwaita-dark" in found, sorted(found)


def test_theme_accent_text_is_legible_on_accent():
    from .theme import discover

    failures = []
    for key, theme in sorted(discover().items()):
        ratio = _contrast(theme.colors["accent_text"], theme.colors["accent"])
        if ratio < 4.5:      # WCAG AA for normal-size text; the button label is 10pt
            failures.append(f"{key}: {ratio:.2f}:1")
    assert not failures, "accent_text unreadable on accent: " + ", ".join(failures)


# Loss-tier legibility. destructive renders a 100%-loss hop, warning a
# partial-loss hop, both painted over the table (view_bg, alternating with
# alt_row) - this is the one thing a traceroute GUI must always be able to
# show. warning must also clear ordinary text by enough that the two loss
# tiers read as different *lightness*, not merely different hue, for viewers
# who can't rely on colour alone.
#
# (pair, minimum ratio). text/view_bg and text_dim/view_bg use the plain
# WCAG AA floors (4.5:1 normal text, 3:1 the large-text/UI-component floor)
# so a dropped-in user theme is held to the same bar, not just whatever the
# bundled themes happened to already clear. Every bundled theme meets 3:1.
CONTRAST_MINIMUMS = {
    ("destructive", "view_bg"): 4.5,
    ("destructive", "alt_row"): 4.5,
    ("warning", "view_bg"): 4.5,
    ("warning", "alt_row"): 4.5,
    ("warning", "text"): 2.0,
    ("text", "view_bg"): 4.5,
    ("text_dim", "view_bg"): 3.0,
    ("accent_text", "accent"): 4.5,
    # The trend triangle and the status dot are non-text UI, so 3:1, not 4.5:1.
    ("success", "view_bg"): 3.0,
    ("success", "alt_row"): 3.0,
    # The Pause button's amber state.
    ("window_bg", "warning"): 4.5,
}


def test_theme_loss_tier_colours_meet_contrast_minimums():
    """Every bundled theme - and any user .theme dropped into the themes
    dir - must clear CONTRAST_MINIMUMS for every pair in step 1's matrix."""
    from .theme import discover

    failures = []
    for key, theme in sorted(discover().items()):
        for (fg, bg), minimum in CONTRAST_MINIMUMS.items():
            ratio = _contrast(theme.colors[fg], theme.colors[bg])
            if ratio < minimum:
                failures.append(
                    f"{key}: {fg}/{bg} = {ratio:.2f}:1, need >= {minimum}:1")
    assert not failures, "contrast below WCAG minimum:\n" + "\n".join(failures)


def test_semantic_colours_do_not_change_with_the_theme():
    """Colour that carries meaning is not decoration. Dracula themed `warning` to an
    olive #a7b508 and `success` to #50fa7b, so a lightly-lossy hop and a recovering
    hop were both green - the palette had eaten the meaning. These come from the
    variant, not the theme, so every dark theme shows one amber and every light theme
    another; only the light/dark split exists, and only because contrast demands it."""
    from .theme import SEMANTIC, discover
    seen = {}
    for key, theme in sorted(discover().items()):
        seen.setdefault(theme.variant, theme.semantic)
        assert theme.semantic is SEMANTIC[theme.variant], key
        assert theme.semantic == seen[theme.variant], key
    assert set(seen) == {"dark", "light"}, sorted(seen)
    assert seen["dark"] != seen["light"], "the two variants must differ"


def test_semantic_colours_are_legible_on_every_theme_table():
    """Fixed hues still have to clear the background they land on, and the table
    backgrounds range from #181825 to #ffffff."""
    from .theme import discover
    failures = []
    for key, theme in sorted(discover().items()):
        for role, colour in theme.semantic.items():
            for bg in ("view_bg", "alt_row"):
                ratio = _contrast(colour, theme.colors[bg])
                if ratio < 4.5:
                    failures.append(f"{key}: {role} on {bg} = {ratio:.2f}:1")
    assert not failures, "semantic colour unreadable:\n" + "\n".join(failures)


if __name__ == "__main__":
    sys.exit(run_tests(dict(globals()), sys.argv))
