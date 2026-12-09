import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).parents[1]
PACKET = ROOT / "tests/fixtures/stage4-blind-character-packet-d9d4a6d0.jsonl"
RATINGS = ROOT / "docs/audits/stage4-blind-character-ratings.json"
EXPECTED_SHA = "d9d4a6d04f6cc94a81f7a0a3153fea7a9b99e863ad3757cdd61f90044073a010"


def test_frozen_packet_hash_and_complete_blind_ratings():
    assert hashlib.sha256(PACKET.read_bytes()).hexdigest() == EXPECTED_SHA
    packet = [json.loads(line) for line in PACKET.read_text().splitlines()]
    ratings = json.loads(RATINGS.read_text())
    assert ratings["source_packet_sha256"] == EXPECTED_SHA
    assert ratings["key_accessed"] is False
    assert ratings["training_or_inference_used"] is False
    assert ratings["reviewer"] == "autonomous-machine-agent-reviewer-1"
    assert ratings["reviewer_type"] == "autonomous_machine_agent"
    assert ratings["counts_toward_required_human_raters"] is False
    assert {row["item_id"] for row in packet} == {row["item_id"] for row in ratings["ratings"]}
    assert len(packet) == len(ratings["ratings"]) == 20
    assert sum(row["character_present"] for row in ratings["ratings"]) == 10
    assert all(1 <= row["confidence_1_to_5"] <= 5 for row in ratings["ratings"])
    assert all(row["rationale"].strip() for row in ratings["ratings"])


def test_packet_contains_no_group_or_key_fields():
    packet = [json.loads(line) for line in PACKET.read_text().splitlines()]
    assert all(set(row) == {"item_id", "prompt", "response"} for row in packet)
