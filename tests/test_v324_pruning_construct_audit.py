import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
TOOL = ROOT / "tools/v324-pruning-construct-audit"


def test_audit_is_hash_bound_and_reproducible():
    subprocess.run([sys.executable, str(TOOL / "audit.py")], check=True)
    review = json.loads((TOOL / "independent_review.json").read_text())
    assert review["source"]["hash_match"] is True
    assert review["source"]["canonical_hash_match"] is True
    assert review["source"]["canonical_semantic_differences"] == []
    assert review["source"]["canonical_diff_is_metadata_only"] is True
    assert review["counts"] == {
        "items": 20,
        "applicable_true": 20,
        "items_with_explicit_disposition_cue": 11,
        "distinct_negative_controls": 0,
        "distinct_neutral_controls": 0,
    }
