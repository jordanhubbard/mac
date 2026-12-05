"""Prepare text-only conditions; no model calls or scoring."""

import hashlib
import json
import random
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = json.loads((HERE / "preregistration.json").read_text())["base_commit"]
KEEP = {
    "skills/mac-cli/SKILL.md",
    "docs/client-bootstrap-contract.md",
    "docs/fleet-registry-schema.md",
    "docs/reference/cli.md",
}


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def prepare(output):
    output.mkdir(parents=True, exist_ok=True)
    conditions = {}
    baseline_code = None
    for condition in "ABC":
        repo = output / ("condition-" + condition)
        subprocess.run(["git", "clone", "--quiet", "--no-local", str(ROOT), str(repo)], check=True)
        git(repo, "checkout", "--quiet", "--detach", BASE)
        paths = git(repo, "ls-files").splitlines()
        texts = [
            p
            for p in paths
            if Path(p).suffix.lower() in {".md", ".mdc", ".rules"}
            or Path(p).name in {".cursorrules", ".clinerules"}
        ]
        if condition != "A":
            for path in texts:
                if condition != "B" or path not in KEEP:
                    (repo / path).unlink()
            (repo / "AGENTS.md").write_text(
                (HERE / ("domain-root.txt" if condition == "B" else "minimal-root.txt")).read_text()
            )
            git(repo, "add", "-u")
            git(repo, "add", "AGENTS.md")
            git(
                repo,
                "-c",
                "user.name=Evaluation",
                "-c",
                "user.email=eval@localhost",
                "commit",
                "-qm",
                "Text condition",
            )
        code = [(p, git(repo, "rev-parse", "HEAD:" + p)) for p in paths if p not in texts]
        if baseline_code is None:
            baseline_code = code
        assert code == baseline_code, "non-text blobs changed"
        assert not git(repo, "status", "--porcelain")
        conditions[condition] = {
            "commit": git(repo, "rev-parse", "HEAD"),
            "text_bytes": sum((repo / p).stat().st_size for p in texts if (repo / p).exists()),
            "non_text_identity": hashlib.sha256(json.dumps(code).encode()).hexdigest(),
        }
    assignments = [(c, i) for c in "ABC" for i in range(1, 4)]
    rng = random.Random(20261205)
    rng.shuffle(assignments)
    manifest = []
    for condition, replicate in assignments:
        identifier = "%016x" % rng.getrandbits(64)
        directory = output / "trials" / identifier
        directory.mkdir(parents=True)
        subprocess.run(
            [
                "git",
                "clone",
                "--quiet",
                "--no-local",
                "--depth",
                "1",
                "--single-branch",
                "--no-tags",
                str(output / ("condition-" + condition)),
                str(directory / "repo"),
            ],
            check=True,
        )
        git(directory / "repo", "remote", "remove", "origin")
        home = directory / "home"
        (home / ".codex").mkdir(parents=True)
        shutil.copy2(Path.home() / ".codex/auth.json", home / ".codex/auth.json")
        (directory / "repo/.venv").symlink_to(Path.home() / ".mac/venv", target_is_directory=True)
        (directory / "repo/.git/info/exclude").write_text(".venv\n")
        manifest.append({"id": identifier, "condition": condition, "replicate": replicate})
    (output / "private-manifest.json").write_text(
        json.dumps({"conditions": conditions, "trials": manifest}, indent=2)
    )
    print(json.dumps(conditions, indent=2))


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
