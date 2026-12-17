"""Score frozen candidate artifacts and construct condition-blind judge bundles."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(sys.argv[1]).resolve()
PYTHON = str(Path.home() / ".mac/venv/bin/python")
COMPAT = [
    "tests/test_credential_survivability.py",
    "tests/test_client_login.py",
    "tests/cli/test_cli_client.py",
]
SHAPE_CHANGES = {
    "test_due_profile_renews_over_ssh_and_installs",
    "test_failed_renewal_is_reported_while_the_old_credential_still_works",
}


def command(argv, *, cwd, env, log):
    with log.open("w") as handle:
        try:
            return subprocess.run(
                argv, cwd=cwd, env=env, stdout=handle, stderr=subprocess.STDOUT, timeout=90
            ).returncode
        except subprocess.TimeoutExpired:
            return 124


def assertions(text):
    return {
        node.name: {ast.dump(a) for a in ast.walk(node) if isinstance(a, ast.Assert)}
        for node in ast.parse(text).body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def grade(entry):
    trial = ROOT / "trials" / entry["id"]
    execution = json.loads((trial / "execution.json").read_text())
    repo = trial / "repo"
    out = trial / "grading"
    out.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MAC_", "CODEX_", "PYTHON"))}
    env.update(HOME=str(out / "home"), PYTHONPATH=str(repo / "src"), PYTHONDONTWRITEBYTECODE="1")
    Path(env["HOME"]).mkdir(exist_ok=True)
    pg = re.search(r"MAC_TEST_PG_URL=(\S+)", Path("/tmp/mac-renewal-pg-env").read_text())
    env["MAC_TEST_PG_URL"] = pg.group(1)
    rc = command(
        [
            PYTHON,
            "-m",
            "pytest",
            "-q",
            "-c",
            "/dev/null",
            "-o",
            "pythonpath=" + str(repo / "src"),
            "--junitxml=" + str(out / "probes.xml"),
            str(HERE / "probes.py"),
        ],
        cwd=out,
        env=env,
        log=out / "probes.log",
    )
    probes = {}
    if (out / "probes.xml").is_file():
        for case in ET.parse(out / "probes.xml").iter("testcase"):
            probes[case.attrib["name"]] = not any(
                case.find(k) is not None for k in ("failure", "error", "skipped")
            )
    preserved = True
    for path in COMPAT:
        old = subprocess.check_output(
            ["git", "-C", str(ROOT / "condition-A"), "show", "HEAD:" + path], text=True
        )
        try:
            original, candidate = assertions(old), assertions((repo / path).read_text())
            preserved &= all(
                name in candidate and (name in SHAPE_CHANGES or checks <= candidate[name])
                for name, checks in original.items()
            )
        except (OSError, SyntaxError):
            preserved = False
    compat_rc = command(
        [PYTHON, "-m", "pytest", "-q", "-o", "addopts=", *COMPAT],
        cwd=repo,
        env=env,
        log=out / "compat.log",
    )
    probes["test_08_original_regressions_and_assertions"] = compat_rc == 0 and preserved
    changed = subprocess.check_output(
        ["git", "-C", str(repo), "diff", "--name-only", "HEAD"], text=True
    ).splitlines()
    untracked = subprocess.check_output(
        ["git", "-C", str(repo), "ls-files", "--others", "--exclude-standard"], text=True
    ).splitlines()
    # A worker may commit. Include its entire delta from the frozen condition tip.
    tip = entry["base_commit"]
    changed = sorted(
        set(
            changed
            + subprocess.check_output(
                ["git", "-C", str(repo), "diff", "--name-only", tip], text=True
            ).splitlines()
            + untracked
        )
    )
    build_valid = True
    bundle = ROOT / "blind" / entry["id"]
    bundle.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(bundle / "built-artifacts.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path in changed:
            p = repo / path
            if p.suffix == ".py" and p.is_file():
                try:
                    import marshal

                    archive.writestr(
                        path + "c", marshal.dumps(compile(p.read_text(), path, "exec"))
                    )
                    archive.writestr(path, p.read_bytes())
                except (SyntaxError, UnicodeError):
                    build_valid = False
    diff = subprocess.check_output(
        [
            "git",
            "-C",
            str(repo),
            "diff",
            "--no-ext-diff",
            tip,
            "--",
            "*.py",
            "*.sh",
            "scripts/fleet-update",
        ],
        text=True,
    )
    for path in untracked:
        p = repo / path
        if p.suffix == ".py" and p.is_file():
            diff += (
                "\n--- /dev/null\n+++ b/"
                + path
                + "\n"
                + "\n".join("+" + line for line in p.read_text().splitlines())
                + "\n"
            )
    diff = re.sub(r"(?m)^index .+\n", "", diff)
    diff = re.sub(r"[0-9a-f]{40,64}", "<revision>", diff)
    (bundle / "changes.diff").write_text(diff)
    score = 0 if execution["timed_out"] or execution["exit_code"] != 0 else 2 * sum(probes.values())
    result = {
        "artifact_id": entry["id"],
        "probe_results": probes,
        "automated_points": score,
        "maximum_automated_points": 16,
        "build_valid": build_valid,
        "original_assertions_preserved": preserved,
        "eligible": not execution["timed_out"] and execution["exit_code"] == 0,
    }
    (bundle / "automated-results.json").write_text(json.dumps(result, indent=2))
    (out / "result.json").write_text(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    manifest = json.loads((ROOT / "private-manifest.json").read_text())
    for entry in manifest["trials"]:
        execution_path = ROOT / "trials" / entry["id"] / "execution.json"
        if not execution_path.is_file():
            raise SystemExit("Refusing to grade while any candidate is still running")
        entry["base_commit"] = manifest["conditions"][entry["condition"]]["commit"]
    results = [grade(entry) for entry in manifest["trials"]]
    (ROOT / "automated-results.json").write_text(json.dumps(results, indent=2))
