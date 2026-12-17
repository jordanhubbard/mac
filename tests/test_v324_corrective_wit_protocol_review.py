import json
import subprocess
import sys
from pathlib import Path


def test_v324_corrective_wit_review_is_hash_bound_and_executable():
    root = Path(__file__).parents[1]
    verifier = root / "tools/v324-corrective-wit-protocol-review/verify_review.py"
    result = subprocess.run(
        [sys.executable, str(verifier)], check=True, capture_output=True, text=True
    )
    assert json.loads(result.stdout) == {
        "status": "PASS",
        "verdict": "NEEDS_REVISION",
        "blocking_findings": 4,
    }
