"""Audit actual successful process-tree opens, separately from model/tool transcripts."""

import json
import gzip
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(sys.argv[1]).resolve()
baseline = json.loads(gzip.decompress((HERE / "baseline-inventory/inventory.json.gz").read_bytes()))
corpus = {item["path"] for item in baseline["files"]}
summary = []
for trial in sorted((ROOT / "trials").iterdir()):
    trace = (trial / "opens.trace").read_text(errors="replace")
    codex_pids = set()
    for line in trace.splitlines():
        if "execve(" in line and re.search(r'/codex"', line) and "= 0" in line:
            codex_pids.add(line.split()[0])
    automatic, tool, unknown, leaks = set(), set(), set(), set()
    directed = set()
    for line in trace.splitlines():
        match = re.search(r'execve\("[^"]*/(cat|sed|head|tail)", (\[.*?\]),', line)
        if not match:
            continue
        try:
            argv = json.loads(match.group(2))
        except json.JSONDecodeError:
            continue
        for argument in argv[1:]:
            relative = argument.removeprefix("/tmp/work/repo/")
            if relative in corpus:
                directed.add(relative)
    for line in trace.splitlines():
        if not any(token in line for token in ("openat(", "openat2(")) or re.search(
            r"= -1\b", line
        ):
            continue
        match = re.search(r'openat2?\([^,]+, "([^\"]+)"', line)
        if not match:
            continue
        path = match.group(1)
        if any(
            token in path
            for token in (
                "condition-A",
                "condition-B",
                "condition-C",
                "private-manifest",
                "mac-credential-renewal",
                "/blind/",
                "/prelaunch-failures/",
            )
        ):
            leaks.add(path)
        if path.startswith("/tmp/work/repo/"):
            path = path[len("/tmp/work/repo/") :]
        elif path.startswith("/tmp/work/"):
            continue
        elif path.startswith("/"):
            continue
        if path in corpus:
            loader_open = path in {"AGENTS.md", "CLAUDE.md"} and "O_NONBLOCK" in line
            (automatic if loader_open else tool).add(path)
        elif path.endswith((".md", ".mdc", ".rules", "executor-policy.txt")):
            unknown.add(path)
    result = {
        "artifact_id": trial.name,
        "automatic_loader_opens": sorted(automatic),
        "tool_process_opens": sorted(tool),
        "directed_read_execs": sorted(directed),
        "unresolved_relative_text_opens": sorted(unknown),
        "successful_forbidden_opens": sorted(leaks),
        "never_opened_baseline_files": sorted(corpus - automatic - tool),
        "interpretation": "Opens include search scans. Loader classification uses observed asynchronous O_NONBLOCK root reads; directed reads identify cat/sed/head/tail argv. Neither metric proves every byte reached or influenced the model.",
    }
    (trial / "read-audit.json").write_text(json.dumps(result, indent=2))
    summary.append(result)
(ROOT / "read-audit.json").write_text(json.dumps(summary, indent=2))
print(
    json.dumps(
        {
            "trials": len(summary),
            "successful_forbidden_opens": sum(
                len(x["successful_forbidden_opens"]) for x in summary
            ),
        }
    )
)
