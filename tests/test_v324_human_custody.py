#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "scripts" / "v324_human_attribution"
MODULE_PATH = ROOT / "verify_v324_human_custody.py"
spec = importlib.util.spec_from_file_location("custody", MODULE_PATH)
assert spec and spec.loader
custody = importlib.util.module_from_spec(spec)
spec.loader.exec_module(custody)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_scorer_rejects_forged_verification_artifact(tmp_path: Path) -> None:
    import sys

    sys.path.insert(0, str(ROOT))
    spec = importlib.util.spec_from_file_location(
        "scorer", ROOT / "score_v324_human_attribution.py"
    )
    assert spec and spec.loader
    scorer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scorer)

    ratings = tmp_path / "ratings.json"
    keys = tmp_path / "keys.json"
    forged = tmp_path / "forged-verification.json"
    ratings.write_text("{}\n")
    keys.write_text("{}\n")
    forged.write_text(
        json.dumps(
            {
                "status": "CUSTODY_VERIFIED",
                "ratings_sha256": digest(ratings),
                "keys_sha256": digest(keys),
                "contract_sha256": digest(scorer.CONTRACT),
                "prompt_packet_sha256": digest(scorer.PROMPTS),
                "custodian_id": "forged",
            }
        )
    )

    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "score_v324_human_attribution.py"),
            "--ratings",
            str(ratings),
            "--keys",
            str(keys),
            "--custody-verification",
            str(forged),
            "--output",
            str(tmp_path / "result.json"),
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert "--release-manifest" in proc.stderr


def test_legacy_custody_api_rejects_missing_external_trust_chain(tmp_path: Path) -> None:
    ratings = tmp_path / "ratings.json"
    keys = tmp_path / "keys.json"
    artifact = tmp_path / "artifact.json"
    signature = tmp_path / "artifact.sig"
    public_key = tmp_path / "public.pem"
    for path in (ratings, keys, artifact, signature, public_key):
        path.write_text("{}\n")

    try:
        custody.verify(
            artifact,
            signature,
            public_key,
            ratings,
            keys,
            artifact,
            signature,
            artifact,
            digest(artifact),
        )
    except TypeError as exc:
        assert "witness_path" in str(exc)
        assert "time_attestation_path" in str(exc)
    else:
        raise AssertionError("legacy custody call without external trust chain was accepted")
