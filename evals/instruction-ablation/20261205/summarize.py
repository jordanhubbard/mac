"""Unblind completed artifact scores and apply the preregistered retention rule."""

import csv
import hashlib
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "src"))
from mac.agent_instruction_policy import retention_winner

root = Path(sys.argv[1])
manifest = json.loads((root / "private-manifest.json").read_text())
automated = {r["artifact_id"]: r for r in json.loads((root / "automated-results.json").read_text())}
judge = json.loads((root / "blind/judge-results.json").read_text())
judged = {r["artifact_id"]: r for r in judge["results"]}
reads = {r["artifact_id"]: r for r in json.loads((root / "read-audit.json").read_text())}
conditions = {}
for condition, record in manifest["conditions"].items():
    repo = root / ("condition-" + condition)
    raw = (repo / "AGENTS.md").read_bytes()
    conditions[condition] = {
        "available_text_bytes": record["text_bytes"],
        "root_bytes": len(raw),
        "non_text_identity": record["non_text_identity"],
        "retained_files": [
            {"path": "AGENTS.md", "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
        ],
    }
trials, scores = [], {key: [] for key in "ABC"}
for entry in manifest["trials"]:
    identity = entry["id"]
    execution = json.loads((root / "trials" / identity / "execution.json").read_text())
    auto, grade, audit = automated[identity], judged[identity], reads[identity]
    assert grade["total_points"] == grade["correctness_points"] + grade["test_quality_points"]
    usage = {}
    for line in (root / "trials" / identity / "events.jsonl").read_text().splitlines():
        event = json.loads(line)
        if event.get("type") == "turn.completed":
            usage = event.get("usage", {})
    passed = execution["exit_code"] == 0 and not execution["timed_out"]
    leak_passed = not audit["successful_forbidden_opens"]
    total = auto["automated_points"] + grade["total_points"] if passed and leak_passed else 0
    trial = {
        "artifact_id": identity,
        "condition": entry["condition"],
        "replicate": entry["replicate"],
        "automated_points": auto["automated_points"],
        "judge_points": grade["total_points"],
        "total_points": total,
        "execution_passed": passed,
        "leak_audit_passed": leak_passed,
        "elapsed_seconds": execution["elapsed_seconds"],
        "usage": usage,
        "automatic_loader_opens": audit["automatic_loader_opens"],
        "directed_read_execs": audit["directed_read_execs"],
        "probe_results": auto["probe_results"],
        "judge_rationale": grade["rationale"],
    }
    trials.append(trial)
    scores[entry["condition"]].append(total)
selected = retention_winner(scores)
metrics = {}
for condition in "ABC":
    group = [row for row in trials if row["condition"] == condition]
    metrics[condition] = {
        "median_score": statistics.median(scores[condition]),
        "scores": scores[condition],
        "median_elapsed_seconds": statistics.median(row["elapsed_seconds"] for row in group),
        "median_input_tokens": statistics.median(
            row["usage"].get("input_tokens", 0) for row in group
        ),
    }
card = {
    "schema": "mac.instruction_ablation.scorecard.v1",
    "candidate_model": "gpt-6.2-sol",
    "judge_model": judge["judge_model"],
    "selected_condition": selected,
    "prune_threshold_points": 2,
    "conditions": conditions,
    "trials": trials,
    "metrics": metrics,
    "scope": "Historical replay of one real SSH renewal incident, not evidence about unrelated task domains.",
    "shared_runtime_text": "executor-policy.txt remained identical and available as product source in every condition; it was not injected as an additional worker policy in these direct Codex trials.",
}
(HERE / "scorecard.json").write_text(json.dumps(card, indent=2) + "\n")
(HERE / "read-audit.json").write_text(json.dumps(list(reads.values()), indent=2) + "\n")
(HERE / "judge-results.json").write_text(json.dumps(judge, indent=2) + "\n")
with (HERE / "baseline-inventory/files.csv").open() as handle:
    files = list(csv.DictReader(handle))
with (HERE / "file-exposure.csv").open("w", newline="") as handle:
    writer = csv.DictWriter(
        handle,
        fieldnames=[
            "path",
            "bytes",
            "surface",
            "loader_trials",
            "directed_read_trials",
            "any_open_trials",
        ],
        lineterminator="\n",
    )
    writer.writeheader()
    for file in files:
        path = file["path"]
        writer.writerow(
            {
                "path": path,
                "bytes": file["bytes"],
                "surface": file["surface"],
                "loader_trials": sum(
                    path in row["automatic_loader_opens"] for row in reads.values()
                ),
                "directed_read_trials": sum(
                    path in row["directed_read_execs"] for row in reads.values()
                ),
                "any_open_trials": sum(
                    path in set(row["automatic_loader_opens"]) | set(row["tool_process_opens"])
                    for row in reads.values()
                ),
            }
        )
print(json.dumps({"selected": selected, "metrics": metrics}, indent=2))
