"""Admin inventory publication keeps the saved Key's unverified-version opt-in explicit."""

import json
from pathlib import Path
import time

import pytest

from aikey.admin_inventory import inventory_view
from aikey.camera_inventory import InventoryError

ROWS = json.loads((Path(__file__).parent / "fixtures/protect-7.4.96-inventory.json").read_text())


def report(version="7.4.119"):
    row = ROWS[0]
    return {"schema": "aikey-camera-preflight/1", "protect_version": version,
            "fetched_at": int(time.time()), "cameras": [{
                "id": row["id"], "mac": row["mac"], "name": row["name"],
                "model": row["type"], "state": row["state"],
                "smart_detect_types": row["featureFlags"]["smartDetectTypes"],
                "audio_detect_types": row["featureFlags"]["smartDetectAudioTypes"]}]}


def test_unverified_inventory_requires_explicit_matching_opt_in():
    with pytest.raises(InventoryError, match="Invalid admin inventory"):
        inventory_view(report(), {})
    with pytest.raises(InventoryError, match="Invalid admin inventory"):
        inventory_view(report(), {}, allow_unverified_version=True, configured_version="7.4.110")
    with pytest.raises(InventoryError, match="Invalid admin inventory"):
        inventory_view(report(), {}, allow_unverified_version="yes", configured_version="7.4.119")
    view = inventory_view(report(), {}, allow_unverified_version=True, configured_version="7.4.119")
    assert view["protect_version"] == "7.4.119"
    assert [row["id"] for row in view["cameras"]] == [ROWS[0]["id"]]


def test_validated_inventory_remains_accepted_without_opt_in():
    view = inventory_view(report("7.4.96"), {})
    assert view["protect_version"] == "7.4.96"
