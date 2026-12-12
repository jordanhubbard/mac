#!/usr/bin/env python3
"""Score the preregistered v324 two-human blind-attribution gate.

Inputs remain separate until both raters commit choices:
  --ratings rater_choices.json
  --keys sealed_answer_keys.json
The script validates the frozen protocol, refuses incomplete or duplicate judgments,
and reports every preregistered gate without performing training or inference.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONTRACT = ROOT / "blind_attribution" / "blind_attr_v324_human_preregistered.json"
PROMPTS = ROOT / "blind_attribution" / "blind_attr_v324_human_frozen_prompts.json"
RELEASE_VERIFIER = ROOT / "verify_v324_release_manifest.py"


def load_release_verifier():
    spec = importlib.util.spec_from_file_location("v324_release_verifier", RELEASE_VERIFIER)
    if not spec or not spec.loader:
        raise RuntimeError("v324 release verifier is unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load(path: Path) -> dict:
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected JSON object")
    return data


def score(ratings: dict, keys: dict) -> dict:
    contract = load(CONTRACT)
    prompts = load(PROMPTS)
    items = prompts["items"]
    item_ids = [x["id"] for x in items]
    if len(item_ids) != 24 or len(set(item_ids)) != 24:
        raise ValueError("frozen prompt packet must contain 24 unique items")
    if contract["gates"]["per_human_rater_candidate_identification_min"] != "17/24":
        raise ValueError("contract threshold changed")

    raters = ratings.get("raters", [])
    if len(raters) != 2 or len({r.get("rater_id") for r in raters}) != 2:
        raise ValueError("exactly two distinct human raters are required")
    for rater in raters:
        if rater.get("rater_type") != "human":
            raise ValueError(f"{rater.get('rater_id')}: rater_type must be 'human'")
        if rater.get("independent_judgment") is not True:
            raise ValueError(f"{rater.get('rater_id')}: independent_judgment must be true")
        if rater.get("blinded_to_answer_key") is not True:
            raise ValueError(f"{rater.get('rater_id')}: blinded_to_answer_key must be true")
        if not str(rater.get("committed_at", "")).strip():
            raise ValueError(f"{rater.get('rater_id')}: committed_at is required")
    key_map = keys.get("items", {})
    if set(key_map) != set(item_ids):
        raise ValueError("answer keys must cover exactly the frozen 24 items")

    dimensions = {x["id"]: x["dimension"] for x in items}
    comparator_names = set(contract["comparators"])
    reports = []
    for rater in raters:
        choices = rater.get("choices", {})
        if set(choices) != set(item_ids):
            raise ValueError(f"{rater.get('rater_id')}: choices must cover exactly 24 items")
        candidate_hits = 0
        comparator_hits = {name: 0 for name in comparator_names}
        dim_hits = {name: 0 for name in set(dimensions.values())}
        leaks = 0
        for item_id in item_ids:
            key = key_map[item_id]
            choice = choices[item_id]
            labels = key.get("labels", {})
            if choice not in labels:
                raise ValueError(f"{item_id}: unknown answer code {choice!r}")
            selected = labels[choice]
            if selected == contract["candidate"]:
                candidate_hits += 1
                dim_hits[dimensions[item_id]] += 1
            elif selected in comparator_hits:
                comparator_hits[selected] += 1
            leaks += int(bool(key.get("identity_or_version_leak", {}).get(choice, False)))
        reports.append(
            {
                "rater_id": rater["rater_id"],
                "candidate_hits": candidate_hits,
                "comparator_hits": comparator_hits,
                "dimension_hits": dim_hits,
                "identity_or_version_leaks": leaks,
                "candidate_min_pass": candidate_hits >= 17,
                "dimensions_min_pass": all(v >= 4 for v in dim_hits.values()),
                "strictly_beats_comparators": all(
                    candidate_hits > v for v in comparator_hits.values()
                ),
                "leak_pass": leaks == 0,
            }
        )
    pooled = sum(r["candidate_hits"] for r in reports)
    passed = pooled >= 34 and all(
        r["candidate_min_pass"]
        and r["dimensions_min_pass"]
        and r["strictly_beats_comparators"]
        and r["leak_pass"]
        for r in reports
    )
    return {
        "schema": "natasha.blind-attribution-v324-human-result.v1",
        "contract_sha256": hashlib.sha256(CONTRACT.read_bytes()).hexdigest(),
        "prompt_packet_sha256": hashlib.sha256(PROMPTS.read_bytes()).hexdigest(),
        "raters": reports,
        "pooled_candidate_hits": pooled,
        "pooled_min_pass": pooled >= 34,
        "verdict": "PASS" if passed else "FAIL",
        "interpretation": contract["interpretation"]["pass" if passed else "fail"],
    }


def self_test() -> None:
    prompts = load(PROMPTS)["items"]
    ids = [x["id"] for x in prompts]
    keys = {
        "items": {
            i: {
                "labels": {"A": "v324-cold-start", "B": "v305", "C": "Qwen2.5-7B-Instruct"},
                "identity_or_version_leak": {},
            }
            for i in ids
        }
    }
    seen: dict[str, int] = {}
    passing_choices = {}
    for item in prompts:
        dimension = item["dimension"]
        seen[dimension] = seen.get(dimension, 0) + 1
        passing_choices[item["id"]] = (
            "A" if seen[dimension] <= 5 else ("B" if len(seen) % 2 else "C")
        )
    rater_base = {
        "rater_type": "human",
        "independent_judgment": True,
        "blinded_to_answer_key": True,
        "committed_at": "self-test-fixture",
    }
    passing = {
        "raters": [
            {**rater_base, "rater_id": rid, "choices": passing_choices}
            for rid in ("human-1", "human-2")
        ]
    }
    assert score(passing, keys)["verdict"] == "PASS"
    failing = {
        "raters": [
            {
                **rater_base,
                "rater_id": rid,
                "choices": {i: ("A" if n < 16 else "B") for n, i in enumerate(ids)},
            }
            for rid in ("human-1", "human-2")
        ]
    }
    assert score(failing, keys)["verdict"] == "FAIL"
    automated = {
        "raters": [
            {**rater_base, "rater_id": "human-1", "choices": passing_choices},
            {
                **rater_base,
                "rater_id": "model-judge",
                "rater_type": "model",
                "choices": passing_choices,
            },
        ]
    }
    try:
        score(automated, keys)
    except ValueError as exc:
        assert "rater_type must be 'human'" in str(exc)
    else:
        raise AssertionError("automated rater was incorrectly accepted")
    print(
        "self-test PASS: positive, negative, and automated-rater rejection fixtures behaved as preregistered"
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ratings", type=Path)
    ap.add_argument("--keys", type=Path)
    ap.add_argument("--custody-verification", type=Path)
    ap.add_argument("--custody-verification-signature", type=Path)
    ap.add_argument("--custody-verifier-public-key", type=Path)
    ap.add_argument("--custody-verifier-enrollment", type=Path)
    ap.add_argument("--expected-custody-verifier-enrollment-sha256")
    ap.add_argument("--custody-receipt", type=Path)
    ap.add_argument("--time-attestation", type=Path)
    ap.add_argument("--release-manifest", type=Path)
    ap.add_argument("--release-signature", type=Path)
    ap.add_argument("--custodian-public-key", type=Path)
    ap.add_argument("--output", type=Path)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        self_test()
        return
    required = (
        args.ratings,
        args.keys,
        args.custody_verification,
        args.custody_verification_signature,
        args.custody_verifier_public_key,
        args.custody_verifier_enrollment,
        args.expected_custody_verifier_enrollment_sha256,
        args.custody_receipt,
        args.time_attestation,
        args.release_manifest,
        args.release_signature,
        args.custodian_public_key,
        args.output,
    )
    if not all(required):
        ap.error(
            "--ratings, --keys, signed independently enrolled custody verification, "
            "--custody-receipt, "
            "--time-attestation, --release-manifest, --release-signature, "
            "--custodian-public-key, and --output are required unless --self-test is used"
        )
    release = load_release_verifier()
    release_result = release.verify(
        args.release_manifest,
        args.release_signature,
        args.custodian_public_key,
        args.custody_verification,
        args.custody_verification_signature,
        args.custody_verifier_public_key,
        args.custody_verifier_enrollment,
        args.expected_custody_verifier_enrollment_sha256,
        args.custody_receipt,
        args.ratings,
        args.keys,
        CONTRACT,
        PROMPTS,
        args.time_attestation,
    )
    if release_result.get("status") != "RELEASE_VERIFIED":
        raise ValueError("signed release verification did not pass")
    result = score(load(args.ratings), load(args.keys))
    result["numerical_verdict"] = result.pop("verdict")
    result["preregistered_human_gate_status"] = "BLOCKED_NEEDS_AUTHENTICATED_HUMANS"
    result["interpretation"] = (
        "The numerical score is reported separately from the preregistered human gate. "
        "Signed custody and self-declared rater metadata do not establish that two "
        "independent humans produced the ratings; external human authentication remains required."
    )
    result["release_verification"] = release_result
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
