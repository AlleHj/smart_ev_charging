# Version: 2026-12-10 - Enhetstester för manifest, HACS, paketstädning och språkfiler (AC-1, AC-2)
"""Verifierar manifest.json, hacs.json, paketstädning och synkroniserade översättningsfiler."""

import json
import re
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
COMPONENT_DIR = PROJECT_ROOT / "custom_components" / "smart_ev_charging"


def _collect_key_paths(data: dict[str, Any], prefix: str = "") -> set[str]:
    """Samlar rekursivt alla nyckelsökvägar i ett JSON-uppslagsverk."""
    paths: set[str] = set()
    for key, value in data.items():
        current = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            paths.update(_collect_key_paths(value, current))
        else:
            paths.add(current)
    return paths


def test_manifest_and_hacs_metadata() -> None:
    """Verifierar AC-1: manifest.json och hacs.json uppfyller 2026-kraven."""
    manifest = json.loads((COMPONENT_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["domain"] == "smart_ev_charging"
    assert manifest["name"] == "Avancerad Elbilsladdning"
    assert re.fullmatch(r"\d+\.\d+\.\d+", manifest["version"]) is not None
    assert manifest["integration_type"] == "service"
    assert manifest["iot_class"] == "local_push"
    assert manifest["after_dependencies"] == [
        "easee",
        "elpris_kvart",
        "frontend",
        "http",
    ]
    assert "dependencies" not in manifest
    assert "categories" not in manifest

    hacs = json.loads((PROJECT_ROOT / "hacs.json").read_text(encoding="utf-8"))
    assert hacs["name"] == "Avancerad Elbilsladdning"
    assert hacs["render_readme"] is True
    assert hacs["homeassistant"] == "2026.10.0"


def test_non_production_files_removed_from_component() -> None:
    """Verifierar AC-1 och AC-22: inga skräpfiler i komponenten, och inbyggt Lovelace-kort + YAML-mall finns."""
    assert not list(COMPONENT_DIR.glob("*.docx"))
    assert not (COMPONENT_DIR / "HELP.md").exists()
    assert not (COMPONENT_DIR / ".gitignore").exists()
    assert not (COMPONENT_DIR / "tests").exists()

    card_js_path = COMPONENT_DIR / "frontend" / "smart-ev-charging-card.js"
    assert card_js_path.is_file()
    js_source = card_js_path.read_text(encoding="utf-8")
    assert 'customElements.define("smart-ev-charging-card"' in js_source
    assert 'customElements.define("smart-ev-charging-card-editor"' in js_source
    for expected_token in (
        "auto_hide",
        "mode_selector_style",
        "show_connection_badge",
        "show_mode_selector",
        "show_price_chart",
        "show_smart_button",
        "show_boost_button",
        "show_optimize_button",
        "show_solar_button",
        "show_schedule_button",
        "show_main_switch_button",
        "show_cost",
        "show_last_cost",
        "show_selected_quarters",
        "show_ready_by",
        "Bil ansluten",
        "Ej ansluten",
        "Smartladda",
        "Solenergiladda",
    ):
        assert expected_token in js_source

    yaml_template_path = COMPONENT_DIR / "frontend" / "dashboard_card.yaml"
    assert yaml_template_path.is_file()
    yaml_source = yaml_template_path.read_text(encoding="utf-8")
    assert "custom:smart-ev-charging-card" in yaml_source
    assert "vertical-stack" in yaml_source


def test_translations_are_complete_and_synchronized() -> None:
    """Verifierar AC-2: strings.json, translations/en.json och translations/sv.json har identiska nycklar."""
    strings = json.loads((COMPONENT_DIR / "strings.json").read_text(encoding="utf-8"))
    en = json.loads(
        (COMPONENT_DIR / "translations" / "en.json").read_text(encoding="utf-8")
    )
    sv = json.loads(
        (COMPONENT_DIR / "translations" / "sv.json").read_text(encoding="utf-8")
    )

    strings_keys = _collect_key_paths(strings)
    en_keys = _collect_key_paths(en)
    sv_keys = _collect_key_paths(sv)

    assert strings_keys == en_keys
    assert strings_keys == sv_keys
    assert "config.abort.elpris_kvart_not_installed" in sv_keys
    assert "config.error.invalid_price_sensor" in sv_keys
    assert "config.error.invalid_price_sensor_type" in sv_keys
    assert "entity.select.max_charge_duration.name" in sv_keys
    assert "entity.sensor.charged_duration.name" in sv_keys
    assert "entity.sensor.charging_status_reason.name" in sv_keys
    assert "entity.switch.optimize_cheapest_quarters.name" in sv_keys
    assert "entity.switch.boost_charge_now.name" in sv_keys

    # Verifiera att SAMTLIGA fält i både ConfigFlow och OptionsFlow har en förklarande data_description
    for flow_section, step_name in (("config", "user"), ("options", "init")):
        for lang_name, lang_doc in (("strings", strings), ("en", en), ("sv", sv)):
            step_obj = lang_doc[flow_section]["step"][step_name]
            data_keys = set(step_obj["data"].keys())
            desc_keys = set(step_obj["data_description"].keys())
            assert data_keys == desc_keys, (
                f"Saknad data_description i {lang_name} ({flow_section}.{step_name})"
            )
            for key, desc_text in step_obj["data_description"].items():
                assert isinstance(desc_text, str) and len(desc_text.strip()) >= 20, (
                    f"För kort hjälptext för {key} i {lang_name}"
                )
