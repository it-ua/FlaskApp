import os
import re
from pathlib import Path

from flask import Flask

ROOT = Path(__file__).parent.parent


def test_tailwind_source_scans_the_app_and_loads_daisyui():
    source = (ROOT / "assets" / "app.css").read_text()
    assert '@import "tailwindcss" source("../app");' in source
    assert '@plugin "./daisyui.mjs"' in source
    assert (ROOT / "assets" / "daisyui.mjs").is_file()


def test_tailwind_script_is_executable_and_pins_versions():
    script = ROOT / "scripts" / "tailwind.sh"
    assert os.access(script, os.X_OK)
    text = script.read_text()
    assert 'TAILWIND_VERSION="' in text
    assert 'DAISYUI_VERSION="' in text


# --- theme ---


def test_light_and_dark_themes_follow_the_system():
    source = (ROOT / "assets" / "app.css").read_text()
    assert "themes: light --default, dark --prefersdark;" in source


def test_both_themes_use_an_indigo_accent():
    source = (ROOT / "assets" / "app.css").read_text()
    themes = re.findall(r'@plugin "\./daisyui-theme\.mjs" \{(.*?)\}', source, re.DOTALL)
    assert {re.search(r"name: \"(\w+)\"", theme).group(1) for theme in themes} == {"light", "dark"}  # pyright: ignore[reportOptionalMemberAccess]
    assert all("--color-primary:" in theme for theme in themes)
    assert (ROOT / "assets" / "daisyui-theme.mjs").is_file()
    assert "daisyui-theme.mjs" in (ROOT / "scripts" / "tailwind.sh").read_text()


# --- font ---


def test_inter_is_local_with_its_license(app: Flask):
    fonts = ROOT / "app" / "static" / "fonts"
    assert (fonts / "InterVariable.woff2").is_file()
    assert "SIL Open Font License" in (fonts / "LICENSE.txt").read_text()
    with app.test_client().get("/static/fonts/InterVariable.woff2") as response:
        assert response.status_code == 200


def test_inter_is_the_sans_font():
    source = (ROOT / "assets" / "app.css").read_text()
    assert 'src: url("../fonts/InterVariable.woff2") format("woff2");' in source
    assert '--font-sans: "Inter",' in source


# --- icons ---

SPRITE = ROOT / "app" / "static" / "img" / "icons.svg"


def test_icon_sprite_has_every_icon_the_templates_use():
    names = set()
    for template in (ROOT / "app" / "templates").rglob("*.html"):
        names |= set(re.findall(r'icon\("([\w-]+)"', template.read_text()))
    sprite = SPRITE.read_text()
    missing = {name for name in names if f'<symbol id="{name}"' not in sprite}
    assert not missing


def test_icons_are_heroicons_with_their_license():
    script = (ROOT / "scripts" / "icons.py").read_text()
    assert 'HEROICONS_VERSION = "' in script
    assert "MIT" in (ROOT / "app" / "static" / "img" / "icons-LICENSE.txt").read_text()
