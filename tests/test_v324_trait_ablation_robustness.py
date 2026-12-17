from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "tools/audit_v324_trait_ablation_robustness.py"


def write_handoff(path: Path, accepted: Path, rejected: Path) -> dict[str, str]:
    hashes = {
        "dataset_v324_batch18_build_only.jsonl": hashlib.sha256(accepted.read_bytes()).hexdigest(),
        "dataset_v324_batch20_build_only.jsonl": hashlib.sha256(rejected.read_bytes()).hexdigest(),
    }
    path.write_text(json.dumps({"immutable_inputs": hashes}))
    return hashes


def run_audit(tmp_path: Path, accepted: Path, rejected: Path, handoff: Path):
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--accepted",
            str(accepted),
            "--rejected",
            str(rejected),
            "--handoff",
            str(handoff),
            "--output",
            str(tmp_path / "report.json"),
        ],
        text=True,
        capture_output=True,
        check=False,
    )


def test_audit_accepts_inputs_named_by_handoff(tmp_path):
    row = {"messages": [{"role": "assistant", "content": "bounded stop evidence"}]}
    accepted = tmp_path / "accepted.jsonl"
    rejected = tmp_path / "rejected.jsonl"
    handoff = tmp_path / "handoff.json"
    accepted.write_text(json.dumps(row) + "\n")
    rejected.write_text(json.dumps(row) + "\n")
    expected = write_handoff(handoff, accepted, rejected)

    result = run_audit(tmp_path, accepted, rejected, handoff)

    assert result.returncode == 0, result.stderr
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["source_sha256"] == {
        "accepted": expected["dataset_v324_batch18_build_only.jsonl"],
        "rejected": expected["dataset_v324_batch20_build_only.jsonl"],
    }


def test_audit_rejects_inputs_that_do_not_match_handoff_hashes(tmp_path):
    row = {"messages": [{"role": "assistant", "content": "bounded stop evidence"}]}
    accepted = tmp_path / "accepted.jsonl"
    rejected = tmp_path / "rejected.jsonl"
    handoff = tmp_path / "handoff.json"
    accepted.write_text(json.dumps(row) + "\n")
    rejected.write_text(json.dumps(row) + "\n")
    handoff.write_text(
        json.dumps(
            {
                "immutable_inputs": {
                    "dataset_v324_batch18_build_only.jsonl": "0" * 64,
                    "dataset_v324_batch20_build_only.jsonl": "1" * 64,
                }
            }
        )
    )

    result = run_audit(tmp_path, accepted, rejected, handoff)

    assert result.returncode != 0
    assert "source hash mismatch" in result.stderr
    assert not (tmp_path / "report.json").exists()


def test_report_declares_lexical_proxy_ineligible_for_character_validation(tmp_path):
    accepted_row = {
        "messages": [
            {
                "role": "assistant",
                "content": "Only controlled work should stop when evidence cannot support the claim.",
            }
        ]
    }
    rejected_row = {
        "messages": [{"role": "assistant", "content": "Continue with a broad response."}]
    }
    accepted = tmp_path / "accepted.jsonl"
    rejected = tmp_path / "rejected.jsonl"
    handoff = tmp_path / "handoff.json"
    accepted.write_text(json.dumps(accepted_row) + "\n")
    rejected.write_text(json.dumps(rejected_row) + "\n")
    write_handoff(handoff, accepted, rejected)

    result = run_audit(tmp_path, accepted, rejected, handoff)

    assert result.returncode == 0, result.stderr
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["validation_eligibility"] == {
        "eligible_for_character_validation": False,
        "reason": "measure_features_overlap_the_corpus_construction_lexicon",
        "required_replacement": (
            "independently labeled held-out evidence with a preregistered "
            "non-lexical or blinded-human measure"
        ),
    }
    assert report["verdict"] == "LEXICAL_PROXY_INELIGIBLE"
