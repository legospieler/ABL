"""Tests for integration metadata."""

import json
from pathlib import Path


def test_manifest() -> None:
    manifest = json.loads(
        Path("custom_components/abl/manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["domain"] == "abl"
    assert manifest["config_flow"] is True
    assert manifest["requirements"] == []
    assert manifest["homeassistant"] == "2026.5.0"
    assert manifest["version"] == "0.1.0-dev10"
    assert manifest["iot_class"] == "local_polling"
