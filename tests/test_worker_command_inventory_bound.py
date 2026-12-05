import json

import pytest

from mac.worker import COMMAND_INVENTORY_MAX_BYTES, _bound_command_inventory


@pytest.mark.parametrize("prefix", ["tool-", "工具-"])
def test_large_inventory_fits_resource_wire_envelope_and_keeps_explicit_probes(prefix):
    names = [prefix + str(i) + "x" * 180 for i in range(4000)]
    original = {
        "schema": "mac.command_inventory.v1",
        "source": "worker_path",
        "available": names + ["git", "cargo"],
        "paths": {"git": "/usr/bin/git", "cargo": "/home/worker/.cargo/bin/cargo"},
        "truncated": False,
        "refreshed_at": "2026-12-05T00:00:00Z",
    }
    result = _bound_command_inventory(original)
    assert len(json.dumps(result).encode()) <= COMMAND_INVENTORY_MAX_BYTES
    assert result["truncated"] is True
    assert {"git", "cargo"} <= set(result["available"])
    assert result["paths"] == {"git": "/usr/bin/git", "cargo": "/home/worker/.cargo/bin/cargo"}
    assert set(result["available"]) <= set(names + ["git", "cargo"])
    assert result["available"] == sorted(result["available"])


def test_overlong_explicit_paths_are_omitted_rather_than_misreported():
    paths = {f"tool-{i}": "/" + "x" * 4000 for i in range(30)}
    result = _bound_command_inventory(
        {"available": list(paths), "paths": paths, "truncated": False}
    )
    assert len(json.dumps(result).encode()) <= COMMAND_INVENTORY_MAX_BYTES
    assert result["truncated"] is True
    assert set(result["paths"]) <= set(result["available"])
    assert all(path == "/" + "x" * 4000 for path in result["paths"].values())


def test_small_inventory_is_preserved():
    value = {"available": ["git"], "paths": {"git": "/bin/git"}, "truncated": False}
    assert _bound_command_inventory(value) == value
    assert value["truncated"] is False
