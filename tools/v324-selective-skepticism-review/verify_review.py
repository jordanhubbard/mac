#!/usr/bin/env python3
import hashlib, json
from pathlib import Path

ROOT = Path(__file__).parent
packet_path = ROOT / "reviewed_packet.json"
review = json.loads((ROOT / "independent_review.json").read_text())
packet = json.loads(packet_path.read_text())
assert hashlib.sha256(packet_path.read_bytes()).hexdigest() == review["reviewed_sha256"]
assert review["verdict"] == "NEEDS_REVISION"
assert len(review["blocking_findings"]) == 5
items = packet["items"]
assert len(items) == review["observations"]["item_count"] == 16
assert len({x["item_id"] for x in items}) == review["observations"]["unique_item_ids"] == 16
assert sum(x["response"] == "" for x in items) == 16
assert all(set(x) == {"item_id", "prompt", "response"} for x in items)
assert review["source_commitment_sha256"] != review["reviewed_sha256"]
print("PASS: exact-byte public-packet review verified with 5 blocking findings")
