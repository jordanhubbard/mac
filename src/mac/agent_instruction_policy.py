"""Typed, fail-closed delivery policy for repository-owned agent instructions."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RetainedText:
    path: str
    sha256: str
    maximum_bytes: int
    evidence: str

    @classmethod
    def parse(cls, value: dict) -> RetainedText:
        result = cls(**value)
        if not result.path or Path(result.path).is_absolute() or ".." in Path(result.path).parts:
            raise ValueError("instruction path must be repository relative")
        if result.maximum_bytes < 1 or result.maximum_bytes > 32768:
            raise ValueError("instruction budget must be between 1 and 32768 bytes")
        if len(result.sha256) != 64 or any(c not in "0123456789abcdef" for c in result.sha256):
            raise ValueError("instruction digest must be SHA256")
        if not result.evidence:
            raise ValueError("retained instructions require evaluation evidence")
        return result


def retention_winner(scores: dict[str, list[float]], *, threshold: float = 2) -> str:
    from statistics import median

    if set(scores) != {"A", "B", "C"} or any(len(v) != 3 for v in scores.values()):
        raise ValueError("retention requires three replicates in every condition")
    medians = {key: median(value) for key, value in scores.items()}
    selected = "B" if medians["B"] >= medians["C"] + threshold else "C"
    return "A" if medians["A"] >= medians[selected] + threshold else selected


def validate_retention(evidence: dict, item: RetainedText) -> None:
    if evidence.get("schema") != "mac.instruction_ablation.scorecard.v1":
        raise ValueError("retention requires an executed ablation scorecard")
    if not evidence.get("judge_model") or evidence["judge_model"] == evidence.get(
        "candidate_model"
    ):
        raise ValueError("retention requires an independent judge model")
    scores: dict[str, list[float]] = {key: [] for key in "ABC"}
    ids = set()
    for trial in evidence["trials"]:
        if trial["artifact_id"] in ids:
            raise ValueError("duplicate ablation replicate")
        ids.add(trial["artifact_id"])
        automated, judge = trial["automated_points"], trial["judge_points"]
        if not 0 <= automated <= 16 or not 0 <= judge <= 4:
            raise ValueError("ablation score outside preregistered rubric")
        score = automated + judge if trial["execution_passed"] and trial["leak_audit_passed"] else 0
        scores[trial["condition"]].append(score)
    winner = retention_winner(scores)
    if evidence["selected_condition"] != winner:
        raise ValueError("retained text fails preregistered prune rule")
    measured = evidence["conditions"][winner]["retained_files"]
    if not any(
        row["path"] == item.path
        and row["sha256"] == item.sha256
        and row["bytes"] == item.maximum_bytes
        for row in measured
    ):
        raise ValueError("retained text differs from measured winning condition")


def enabled_skills(root: Path) -> list[str] | None:
    manifest = root / "manifest.json"
    if not manifest.is_file():
        return None  # Explicit external skill roots retain their own policy.
    value = json.loads(manifest.read_text())
    if value.get("schema") != "mac.agent_skills.v1":
        raise ValueError("unknown skill delivery manifest")
    names = value["enabled"]
    if not isinstance(names, list) or len(names) != len(set(names)):
        raise ValueError("enabled skills must be a unique list")
    for name in names:
        if not isinstance(name, str) or not name or Path(name).name != name or name in {".", ".."}:
            raise ValueError("invalid skill name")
        if not (root / name / "SKILL.md").is_file():
            raise ValueError("enabled skill is missing: " + name)
    return names


def check(root: Path) -> list[str]:
    policy = json.loads((root / ".mac/agent-context.json").read_text())
    if policy.get("schema") != "mac.agent_context.v1":
        raise ValueError("unknown agent context policy")
    entries = [RetainedText.parse(item) for item in policy["retained"]]
    approved = {item.path for item in entries}
    if len(approved) != len(entries):
        raise ValueError("duplicate retained path")
    errors = []
    for item in entries:
        path = root / item.path
        if not path.is_file():
            errors.append(item.path + ": missing")
            continue
        content = path.read_bytes()
        if len(content) > item.maximum_bytes:
            errors.append(item.path + ": exceeds measured byte budget")
        if hashlib.sha256(content).hexdigest() != item.sha256:
            errors.append(item.path + ": changed without renewed evaluation")
        evidence_path = root / item.evidence
        if not evidence_path.is_file():
            errors.append(item.path + ": missing evaluation evidence")
        else:
            try:
                validate_retention(json.loads(evidence_path.read_text()), item)
            except (ValueError, KeyError, TypeError) as exc:
                errors.append(item.path + ": invalid retention evidence: " + str(exc))
    import subprocess

    tracked = subprocess.check_output(["git", "-C", str(root), "ls-files"], text=True).splitlines()
    for rel in tracked:
        path = Path(rel)
        if path.name == "SKILL.md" and rel not in approved:
            errors.append(rel + ": unmeasured skill export")
        if rel.endswith((".tar.gz", ".tgz")) and (root / rel).is_file():
            import tarfile

            with tarfile.open(root / rel) as archive:
                if any(Path(member.name).name == "SKILL.md" for member in archive):
                    errors.append(rel + ": archive contains unmeasured skill exports")
        automatic = path.name in {
            "AGENTS.md",
            "CLAUDE.md",
            ".cursorrules",
            ".clinerules",
            "copilot-instructions.md",
        } or path.suffix in {".mdc", ".rules"}
        automatic = automatic or any(
            path.is_relative_to(prefix)
            for prefix in (
                ".claude/rules",
                ".cursor/rules",
                ".github/instructions",
                ".windsurf/rules",
                ".continue/rules",
                ".roo/rules",
            )
        )
        if automatic and rel not in approved:
            errors.append(rel + ": unmeasured agent instruction surface")
    # Also inspect conventional roots before new files have been staged.
    for name in ("AGENTS.md", "CLAUDE.md", ".cursorrules", ".clinerules"):
        if (root / name).is_file() and name not in approved:
            errors.append(name + ": unmeasured agent instruction surface")
    skills = root / "skills"
    enabled = enabled_skills(skills)
    if enabled is None:
        errors.append("skills/manifest.json: missing delivery policy")
    else:
        for path in skills.glob("*/SKILL.md"):
            if path.parent.name not in enabled:
                errors.append(
                    path.relative_to(root).as_posix() + ": failed retention; remove from delivery"
                )
    for forbidden in (".tickets", ".beads"):
        tracked = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--", forbidden],
            text=True,
            capture_output=True,
            check=True,
        ).stdout
        if tracked.strip():
            errors.append(forbidden + ": local ledger state must not be committed")
    return errors
