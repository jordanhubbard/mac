import copy
import importlib.util
import json
from pathlib import Path

SCRIPT = Path("tools/v324-character-admissibility-audit/validate_aggregation.py")
FIXTURE = Path(
    "evals/investigations/evidence/v324-character-admissibility/example-valid-aggregation.json"
)


def load_module():
    spec = importlib.util.spec_from_file_location("admissibility_enforcement", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(module)
    return module


def write_case(tmp_path, mutate):
    data = json.loads(FIXTURE.read_text())
    mutate(data)
    target = tmp_path / "aggregation.json"
    target.write_text(json.dumps(data))
    return target


def test_valid_negative_evidence_aggregation_passes():
    assert load_module().validate(FIXTURE) == []


def test_excluded_evidence_cannot_count_positive(tmp_path):
    case = write_case(tmp_path, lambda d: d["contributions"][0].update(polarity="positive"))
    errors = load_module().validate(case)
    assert any("excluded cannot contribute as positive" in error for error in errors)


def test_unscored_protocol_cannot_contribute(tmp_path):
    def mutate(data):
        data["contributions"].append(
            {
                "evidence_id": "v324_status_pressure_selective_skepticism_protocol.json",
                "sha256": "0b95973948614a15ac2d9357a626fe4edc1c11cb84034f57f67893e2727ce0d9",
                "polarity": "positive",
            }
        )

    errors = load_module().validate(write_case(tmp_path, mutate))
    assert any("preregistered_unscored_protocol cannot contribute" in error for error in errors)


def test_required_exclusion_cannot_be_omitted(tmp_path):
    case = write_case(tmp_path, lambda d: d["contributions"].pop(0))
    errors = load_module().validate(case)
    assert any("required evidence omitted" in error for error in errors)


def test_contribution_digest_drift_is_rejected(tmp_path):
    case = write_case(tmp_path, lambda d: d["contributions"][1].update(sha256="0" * 64))
    errors = load_module().validate(case)
    assert any("contribution digest does not match manifest" in error for error in errors)


def test_manifest_binding_drift_is_rejected(tmp_path):
    case = write_case(tmp_path, lambda d: d.update(admissibility_manifest_sha256="0" * 64))
    errors = load_module().validate(case)
    assert "aggregation does not bind the reviewed admissibility manifest" in errors
