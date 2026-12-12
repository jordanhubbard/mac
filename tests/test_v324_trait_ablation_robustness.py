from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "tools/audit_v324_trait_ablation_robustness.py"


def test_audit_rejects_inputs_that_do_not_match_immutable_hashes(tmp_path):
    row = {"messages": [{"role": "assistant", "content": "bounded stop evidence"}]}
    accepted = tmp_path / "accepted.jsonl"
    rejected = tmp_path / "rejected.jsonl"
    accepted.write_text(json.dumps(row) + "\n")
    rejected.write_text(json.dumps(row) + "\n")

    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--accepted",
            str(accepted),
            "--rejected",
            str(rejected),
            "--output",
            str(tmp_path / "report.json"),
        ],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    assert "source hash mismatch" in result.stderr
    assert not (tmp_path / "report.json").exists()
