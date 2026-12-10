import importlib.util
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


def test_canonical_threshold_rename_requires_equal_values():
    spec = importlib.util.spec_from_file_location("v324_pruning_audit", TOOL / "audit.py")
    assert spec is not None and spec.loader is not None
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)

    reviewed = {"scoring": {"natasha_pass_min": 17}}
    canonical = {"scoring": {"candidate_pass_min": 999}}

    assert audit._semantic_differences(reviewed, canonical)
