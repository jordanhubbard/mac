#!/usr/bin/env python3
"""Inventory tracked agent-facing prose and conservatively classify every Markdown block."""

from __future__ import annotations

import argparse
import csv
import hashlib
import gzip
import io
import tarfile
import json
import re
import subprocess
from collections import Counter
from pathlib import Path

CATEGORIES = ("restates_code_or_types", "mechanically_enforceable", "irreducible_judgment")
# These are existing executable contracts, not promises of enforcement.
ENFORCEMENT = [
    (
        r"(?i)scope|bearer|credential|token",
        ["tests/test_client_principals.py", "tests/test_client_profiles.py"],
    ),
    (
        r"(?i)worktree|checkout|git add|git commit",
        ["tests/test_worktree_preservation.py", "tests/test_repository_hygiene.py"],
    ),
    (
        r"(?i)fleet.*target|fleets.yaml|hostname|SSH",
        ["tests/test_fleet_ssh.py", "tests/test_fleet_update_script.py"],
    ),
    (r"(?i)sandbox|host package|sudo", ["tests/test_executor_sandbox.py"]),
    (r"(?i)lease|claim|dispatch|no_dispatch|task.*state", ["tests/test_task_ledger_audit.py"]),
    (r"(?i)handoff|evidence", ["tests/test_task_handoff_convention.py"]),
    (r"(?i)secret|redact|operational learning", ["tests/test_fleet_learning.py"]),
    (r"(?i)beads|dolt|\.tickets", ["tests/test_repository_hygiene.py"]),
    (r"(?i)operator.*identit|personal.*host|username", ["tests/test_docs_no_operator_identity.py"]),
]


def tracked(root: Path, ref: str | None):
    args = [
        "git",
        "-C",
        str(root),
        *(["ls-tree", "-r", "--name-only", ref] if ref else ["ls-files"]),
    ]
    return subprocess.check_output(args, text=True).splitlines()


def read(root, path, ref):
    return (
        subprocess.check_output(["git", "-C", str(root), "show", ref + ":" + path])
        if ref
        else (root / path).read_bytes()
    )


def is_text(path):
    p = Path(path)
    return p.suffix.lower() in {".md", ".mdc", ".rules", ".rst"} or p.name in {
        ".cursorrules",
        ".clinerules",
        "executor-policy.txt",
    }


def blocks(text):
    lines = text.splitlines()
    start = None
    fence = None
    for number, line in enumerate(lines, 1):
        if line.lstrip().startswith(("```", "~~~")):
            fence = None if fence else line.lstrip()[:3]
        if line.strip() and start is None:
            start = number
        if start is not None and (not line.strip() and fence is None or number == len(lines)):
            end = number if line.strip() else number - 1
            yield start, end, "\n".join(lines[start - 1 : end])
            start = None


def atomic_claims(text):
    # Keep runnable examples intact; separate prose statements and list/table rows.
    if text.lstrip().startswith(("```", "~~~")):
        yield text
        return
    rows = re.split(r"\n(?=\s*(?:[-*+] |[0-9]+[.)] |\|))", text)
    for row in rows:
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z`*])", row):
            if sentence.strip():
                yield sentence.strip()


def classify(text, paths):
    evidence = sorted(
        {p for pattern, refs in ENFORCEMENT if re.search(pattern, text) for p in refs if p in paths}
    )
    code_refs = sorted(
        {p for p in re.findall(r"(?:src|tests|scripts)/[A-Za-z0-9_./-]+", text) if p in paths}
    )
    if text.startswith("```") or re.search(
        r"(?m)^\s*(?:def |class |\$? ?mac |git |python[3 ]|npm |uv )", text
    ):
        return (
            CATEGORIES[0],
            "Executable/API example; use parser help, types or source as authority",
            code_refs + evidence,
        )
    if re.search(
        r"(?i)\b(must|never|always|required|only|refuse|fails?|enforc|do not|don't|shall|cannot)\b",
        text,
    ):
        return (
            CATEGORIES[1],
            "Observable requirement; existing references are candidates, not proof of complete enforcement",
            code_refs + evidence,
        )
    if code_refs or re.search(r"`[A-Za-z_]\w*\([^`]*\)`", text):
        return (
            CATEGORIES[0],
            "Describes named implementation; replace duplicated reference with generated API data",
            code_refs + evidence,
        )
    return (
        CATEGORIES[2],
        "Conservative residual judgment/reference; no claim of empirical value",
        evidence,
    )


def inventory(root, output, ref=None):
    paths = set(tracked(root, ref))
    files, claims = [], []
    sources = [(path, read(root, path, ref), None, None) for path in sorted(paths) if is_text(path)]
    for container in sorted(p for p in paths if p.endswith((".tar.gz", ".tgz"))):
        with tarfile.open(fileobj=io.BytesIO(read(root, container, ref))) as archive:
            for member in archive:
                if member.isfile() and is_text(member.name):
                    sources.append(
                        (
                            container + "::" + member.name,
                            archive.extractfile(member).read(),
                            container,
                            member.name,
                        )
                    )
    for path, raw, archive_name, member_name in sources:
        items = []
        for start, end, block in blocks(raw.decode("utf-8", errors="replace")):
            for ordinal, content in enumerate(atomic_claims(block)):
                category, reason, evidence = classify(content, paths)
                item = {
                    "id": hashlib.sha256(
                        (path + ":" + str(start) + ":" + str(ordinal) + ":" + content).encode()
                    ).hexdigest()[:20],
                    "path": path,
                    "line_start": start,
                    "line_end": end,
                    "text": content,
                    "classification": category,
                    "classification_basis": reason,
                    "candidate_enforcement": evidence,
                    "verified_enforcement": False,
                    "classification_method": "conservative_rule_based_first_pass",
                }
                claims.append(item)
                items.append(category)
        files.append(
            {
                "path": path,
                "bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "surface": "skill"
                if Path(path).name == "SKILL.md"
                else "root_instruction"
                if path in {"AGENTS.md", "CLAUDE.md"}
                else "rule"
                if Path(path).suffix in {".mdc", ".rules"}
                else "document",
                "claim_counts": dict(Counter(items)),
                "archive": archive_name,
                "archive_member": member_name,
            }
        )
    output.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps({"files": files, "claims": claims}, indent=2) + "\n").encode()
    (output / "inventory.json.gz").write_bytes(gzip.compress(payload, mtime=0))
    with (output / "files.csv").open("w") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=["path", "bytes", "surface", "sha256"], lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows({k: f[k] for k in writer.fieldnames} for f in files)
    print(
        json.dumps(
            {
                "files": len(files),
                "bytes": sum(f["bytes"] for f in files),
                "blocks": len(claims),
                "classifications": dict(Counter(c["classification"] for c in claims)),
            }
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--ref")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    inventory(args.root, args.output, args.ref)
