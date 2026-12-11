import importlib.util
from pathlib import Path

SCRIPT = Path("tools/v324-character-admissibility-audit/verify_review.py")


def load_module():
    spec = importlib.util.spec_from_file_location("admissibility_review", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(module)
    return module


def test_review_reproduces_single_blocking_finding():
    module = load_module()
    assert module.verify() == [
        "v324_status_pressure_selective_skepticism_protocol.json: missing sha256 binding"
    ]
