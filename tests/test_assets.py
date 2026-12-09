import os
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_tailwind_source_scans_the_app_and_loads_daisyui():
    source = (ROOT / "assets" / "app.css").read_text()
    assert '@import "tailwindcss" source("../app");' in source
    assert '@plugin "./daisyui.mjs";' in source
    assert (ROOT / "assets" / "daisyui.mjs").is_file()


def test_tailwind_script_is_executable_and_pins_versions():
    script = ROOT / "scripts" / "tailwind.sh"
    assert os.access(script, os.X_OK)
    text = script.read_text()
    assert 'TAILWIND_VERSION="' in text
    assert 'DAISYUI_VERSION="' in text
