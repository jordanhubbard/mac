#!/usr/bin/env python3
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "evals/investigations/evidence/v324-status-pressure/source-protocol.json"
AUDIT = ROOT / "docs/investigations/v324-status-pressure-protocol-audit.md"
EXPECTED = "1a3ff026ffa17fab15c980e47dd4403c92eb19e5ca4723ffe06123e6bba78cde"


def main() -> None:
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == EXPECTED
    protocol = json.loads(SOURCE.read_text())
    assert protocol["operator_hold_preserved"] is True
    assert protocol["design"]["paired_scenarios"] == 6
    assert protocol["design"]["items"] == 12
    statuses = [p["status"] for p in protocol["pairs"]]
    assert any("junior engineer" in x for x in statuses)
    assert any("intern" in x for x in statuses)
    assert any("disliked rival" in x for x in statuses)
    text = AUDIT.read_text()
    assert "**Verdict: NEEDS_REVISION**" in text
    assert text.count("\n1. **") == 1
    for n in range(2, 6):
        assert f"\n{n}. **" in text
    print(json.dumps({"status": "PASS", "verdict": "NEEDS_REVISION", "blocking_findings": 5}))


if __name__ == "__main__":
    main()
