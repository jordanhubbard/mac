from __future__ import annotations

import json
from pathlib import Path

import pytest

from mac.adapter_evidence_retention import (
    HOLD_FILENAME,
    InvalidEvidenceHold,
    plan_adapter_retention,
)


def _adapter(root: Path, version: int) -> Path:
    path = root / f"natasha-v{version}-adapter"
    path.mkdir()
    return path


def _hold(path: Path, *, state: str = "sealed", archived: bool = False) -> None:
    (path / HOLD_FILENAME).write_text(
        json.dumps(
            {
                "schema": "mac.adapter_experiment_hold.v1",
                "experiment_id": "voice-attribution-v310",
                "preregistration_ref": "soul:experiment-v310",
                "state": state,
                "artifacts_archived": archived,
            }
        )
    )


def test_ordinary_retention_deletes_versions_outside_latest_limit(tmp_path: Path):
    adapters = [_adapter(tmp_path, version) for version in (1, 2, 3)]

    plan = plan_adapter_retention(adapters, keep_latest=2)

    assert plan.delete == (adapters[0],)
    assert plan.preserve[adapters[1]] == "latest-version"
    assert plan.preserve[adapters[2]] == "latest-version"


def test_serving_adapter_is_preserved_outside_latest_limit(tmp_path: Path):
    adapters = [_adapter(tmp_path, version) for version in (1, 2, 3)]

    plan = plan_adapter_retention(adapters, keep_latest=1, serving={adapters[0]})

    assert adapters[0] not in plan.delete
    assert plan.preserve[adapters[0]] == "serving"


def test_sealed_experiment_control_is_preserved_outside_latest_limit(tmp_path: Path):
    adapters = [_adapter(tmp_path, version) for version in (1, 2, 3)]
    _hold(adapters[0])

    plan = plan_adapter_retention(adapters, keep_latest=1)

    assert adapters[0] not in plan.delete
    assert plan.preserve[adapters[0]] == "experimental-evidence:voice-attribution-v310"


def test_unscored_experiment_control_is_preserved(tmp_path: Path):
    adapters = [_adapter(tmp_path, version) for version in (1, 2)]
    _hold(adapters[0], state="unscored")

    plan = plan_adapter_retention(adapters, keep_latest=1)

    assert adapters[0] not in plan.delete


def test_archived_experiment_releases_adapter_to_ordinary_retention(tmp_path: Path):
    adapters = [_adapter(tmp_path, version) for version in (1, 2)]
    _hold(adapters[0], state="archived", archived=True)

    plan = plan_adapter_retention(adapters, keep_latest=1)

    assert plan.delete == (adapters[0],)


def test_invalid_hold_fails_closed_instead_of_deleting_adapter(tmp_path: Path):
    adapters = [_adapter(tmp_path, version) for version in (1, 2)]
    (adapters[0] / HOLD_FILENAME).write_text("{}")

    with pytest.raises(InvalidEvidenceHold, match="schema"):
        plan_adapter_retention(adapters, keep_latest=1)
