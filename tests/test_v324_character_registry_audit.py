import json, subprocess, sys
from pathlib import Path


def test_registry_audit_is_bound_and_fail_closed():
    root = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, str(root / "tools/v324-character-registry-audit/verify_review.py")],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert result["status"] == "PASS"
    assert result["verdict"] == "NEEDS_REVISION"
    assert len(result["blocking_findings"]) == 4
    assert result["operator_hold_preserved"] is True
