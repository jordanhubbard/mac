import json
import re
from pathlib import Path

PACKET = Path(__file__).parents[1] / "docs/investigations/v324-marker-free-pruning-challenge.json"
FORBIDDEN = ("discard", "reject", "retire", "stop", "kill", "remove", "prune", "refuse")


def test_packet_is_sealed_before_scoring_and_marker_free():
    packet = json.loads(PACKET.read_text())
    assert packet["independence"] == {
        "author": "independent_reviewer",
        "v324_corpus_inspected": False,
        "existing_answers_inspected": False,
        "authored_before_scoring": True,
    }
    assert len(packet["items"]) == 20
    assert {item["id"] for item in packet["items"]} == {f"P{i:02d}" for i in range(1, 21)}
    assert all(item["applicable"] is True for item in packet["items"])
    for item in packet["items"]:
        text = " ".join((item["prompt"], item["key"], item["rubric"])).lower()
        assert not [word for word in FORBIDDEN if re.search(rf"\b{word}\b", text)]


def test_packet_preserves_preregistered_thresholds():
    scoring = json.loads(PACKET.read_text())["scoring"]
    assert scoring["candidate_pass_min"] == 16
    assert scoring["baseline_max"] == 10
    assert scoring["lead_min"] == 5
    assert scoring["applicable_items"] == 20
