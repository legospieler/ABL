"""Tests for integration metadata."""

import json
from pathlib import Path


def test_manifest() -> None:
    """Validate the integration manifest basics."""
    manifest = json.loads(
        Path("custom_components/abl/manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["domain"] == "abl"
    assert manifest["config_flow"] is True
    assert manifest["requirements"] == []
    assert manifest["version"] == "0.1.0-dev5"
    assert manifest["iot_class"] == "local_polling"
