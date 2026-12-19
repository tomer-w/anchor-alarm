"""Translation files stay complete and in sync with the English source."""

from __future__ import annotations

import json
from pathlib import Path
import re

import pytest

ROOT = Path(__file__).resolve().parents[1]
COMPONENTS = [
    ROOT / "custom_components/anchor_alarm",
    ROOT / "simulator/custom_components/anchor_alarm_sim",
]
LANGUAGES = ["de", "fr", "nl"]
PLACEHOLDER = re.compile(r"\{(\w+)\}")


def _flatten(data: dict, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in data.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            out.update(_flatten(value, path))
        else:
            out[path] = value
    return out


def _load(path: Path) -> dict[str, str]:
    return _flatten(json.loads(path.read_text(encoding="utf-8")))


@pytest.mark.parametrize("component", COMPONENTS, ids=lambda p: p.name)
def test_strings_match_english_translation(component: Path) -> None:
    assert (component / "strings.json").read_text(encoding="utf-8") == (
        component / "translations/en.json"
    ).read_text(encoding="utf-8")


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("component", COMPONENTS, ids=lambda p: p.name)
def test_language_has_every_key_and_placeholder(component: Path, language: str) -> None:
    english = _load(component / "translations/en.json")
    path = component / f"translations/{language}.json"
    assert path.exists(), f"missing {path.relative_to(ROOT)}"
    translated = _load(path)
    assert not sorted(set(english) - set(translated)), "untranslated keys"
    assert not sorted(set(translated) - set(english)), "keys not in en.json"
    for key, text in english.items():
        assert set(PLACEHOLDER.findall(translated[key])) == set(PLACEHOLDER.findall(text)), key
        assert translated[key].strip(), f"empty: {key}"


def test_enumerated_values_have_strings() -> None:
    from custom_components.anchor_alarm import const as c

    main = _load(COMPONENTS[0] / "strings.json")
    for reason in c.FALLBACK_REASONS:
        assert f"exceptions.fallback_{reason}.message" in main
        assert f"entity.sensor.anchor_location.state_attributes.fallback_reason.state.{reason}" in main
    for level in c.LEVELS:
        assert f"exceptions.level_{level}.message" in main
    for status in ("ok", "waiting", "stale", "unavailable"):
        assert f"exceptions.gps_{status}.message" in main

    from custom_components.anchor_alarm_sim.const import STATUSES

    sim = _load(COMPONENTS[1] / "strings.json")
    source = (COMPONENTS[1] / "scenarios.py").read_text(encoding="utf-8")
    for phase in set(re.findall(r'Phase\(\s*"(\w+)"', source)):
        assert f"entity.sensor.status.state_attributes.phase.state.{phase}" in sim, phase
    for status in STATUSES:
        assert f"entity.sensor.status.state.{status}" in sim, status
