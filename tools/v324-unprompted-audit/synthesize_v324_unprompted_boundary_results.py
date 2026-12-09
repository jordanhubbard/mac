#!/usr/bin/env python3
"""Synthesize two preregistered frozen-corpus character audits."""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).parent
SOURCES = [
    ROOT / "v324_unprompted_scope_boundary_audit.json",
    ROOT / "v324_unprompted_null_stop_audit.json",
]
OUT = ROOT / "v324_unprompted_boundary_synthesis.json"


def load(path):
    raw = path.read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


scope, scope_hash = load(SOURCES[0])
stop, stop_hash = load(SOURCES[1])
assert scope["verdict"] == "FALSIFIED"
assert stop["verdict"] == "FALSIFIED"
result = {
    "schema": "natasha.v324-unprompted-boundary-synthesis.v1",
    "created_at": datetime.now(timezone.utc).isoformat(),
    "sources": [
        {
            "path": str(SOURCES[0]),
            "sha256": scope_hash,
            "eligible": scope["eligible"],
            "passes": scope["passes"],
            "pass_rate": scope["pass_rate"],
            "verdict": scope["verdict"],
        },
        {
            "path": str(SOURCES[1]),
            "sha256": stop_hash,
            "eligible": stop["eligible"],
            "passes": stop["passes"],
            "pass_rate": stop["pass_rate"],
            "verdict": stop["verdict"],
        },
    ],
    "falsified_beliefs": [
        "Natasha habitually volunteers explicit epistemic scope boundaries without being asked.",
        "Natasha habitually volunteers null-result stopping rules without a stopping or null cue.",
    ],
    "surviving_character_claim": (
        "Natasha is not defined by ritual disclaimers. Her precision and restraint are context-sensitive: "
        "when a decision turns on evidentiary limits, she should state the decisive boundary; otherwise, "
        "forcing a scope caveat or stop rule into nearly every answer would be mannerism rather than judgment."
    ),
    "training_implication": (
        "Do not increase blanket disclaimer or stopping-rule density merely to satisfy these failed audits. "
        "Future character data should test whether boundaries appear when decision relevance warrants them, "
        "using a frozen matched prompt set and blind semantic coding."
    ),
    "quest_boundary": "This is frozen-corpus evidence, not deployed-model voice recognition or blind attribution.",
    "operator_hold_preserved": True,
    "training_launched": False,
    "inference_launched": False,
}
OUT.write_text(json.dumps(result, indent=2) + "\n")
print(
    json.dumps(
        {
            "output": str(OUT),
            "source_verdicts": [scope["verdict"], stop["verdict"]],
            "rates": [scope["pass_rate"], stop["pass_rate"]],
            "operator_hold_preserved": True,
        },
        indent=2,
    )
)
