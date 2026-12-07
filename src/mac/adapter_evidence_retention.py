"""Fail-closed retention planning for experiment adapter artifacts."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Iterable

HOLD_FILENAME = "adapter-experiment-hold.json"
HOLD_SCHEMA = "mac.adapter_experiment_hold.v1"
_HELD_STATES = {"sealed", "unscored"}


class InvalidEvidenceHold(ValueError):
    """An evidence marker exists but cannot safely authorize deletion."""


@dataclass(frozen=True)
class RetentionPlan:
    delete: tuple[Path, ...]
    preserve: dict[Path, str]


def _version(path: Path) -> int:
    name = path.name
    marker = "-v"
    if marker not in name or not name.endswith("-adapter"):
        raise ValueError(f"adapter path has no version: {path}")
    raw = name.rsplit(marker, 1)[1].removesuffix("-adapter")
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"adapter path has invalid version: {path}") from exc


def _evidence_reason(path: Path) -> str | None:
    marker = path / HOLD_FILENAME
    if not marker.exists():
        return None
    try:
        data = json.loads(marker.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise InvalidEvidenceHold(f"invalid evidence hold {marker}: {exc}") from exc
    if data.get("schema") != HOLD_SCHEMA:
        raise InvalidEvidenceHold(f"invalid evidence hold schema in {marker}")
    experiment_id = data.get("experiment_id")
    preregistration_ref = data.get("preregistration_ref")
    state = data.get("state")
    archived = data.get("artifacts_archived")
    if not isinstance(experiment_id, str) or not experiment_id.strip():
        raise InvalidEvidenceHold(f"missing experiment_id in {marker}")
    if not isinstance(preregistration_ref, str) or not preregistration_ref.strip():
        raise InvalidEvidenceHold(f"missing preregistration_ref in {marker}")
    if state not in _HELD_STATES | {"archived"}:
        raise InvalidEvidenceHold(f"invalid state in {marker}")
    if not isinstance(archived, bool):
        raise InvalidEvidenceHold(f"artifacts_archived must be boolean in {marker}")
    if state == "archived":
        if not archived:
            raise InvalidEvidenceHold(f"archived hold lacks archived artifacts in {marker}")
        return None
    if archived:
        raise InvalidEvidenceHold(f"active evidence hold cannot be archived in {marker}")
    return f"experimental-evidence:{experiment_id}"


def plan_adapter_retention(
    adapters: Iterable[Path],
    *,
    keep_latest: int,
    serving: set[Path] | None = None,
) -> RetentionPlan:
    """Classify adapters without mutating disk. Invalid holds abort the plan."""
    if keep_latest < 0:
        raise ValueError("keep_latest must be non-negative")
    ordered = tuple(sorted((Path(path) for path in adapters), key=_version))
    latest = set(ordered[-keep_latest:]) if keep_latest else set()
    serving = {Path(path) for path in (serving or set())}
    preserve: dict[Path, str] = {}
    delete: list[Path] = []
    for path in ordered:
        reason = _evidence_reason(path)
        if path in serving:
            preserve[path] = "serving"
        elif reason is not None:
            preserve[path] = reason
        elif path in latest:
            preserve[path] = "latest-version"
        else:
            delete.append(path)
    return RetentionPlan(delete=tuple(delete), preserve=preserve)
