#!/usr/bin/env python3
import json
import sys
from collections import Counter

PAIR_COUNT = 38
RATER_COUNT = 3
MIN_ACCEPTED_ITEMS = 27
MIN_ACCEPTED_PER_RATER = 20
VALID = {"accepted", "rejected", "tie"}


def validate(rows):
    expected = {
        (item, rater) for item in range(1, PAIR_COUNT + 1) for rater in range(1, RATER_COUNT + 1)
    }
    if any(type(row.get("item")) is not int or type(row.get("rater")) is not int for row in rows):
        raise ValueError("item and rater identifiers must be JSON integers")
    observed = {(row["item"], row["rater"]) for row in rows}
    if len(rows) != len(observed) or observed != expected:
        raise ValueError("ratings must contain exactly one judgment for every item-rater cell")
    if any(row["choice"] not in VALID for row in rows):
        raise ValueError("choice must be accepted, rejected, or tie")
    by_item = {
        item: Counter(row["choice"] for row in rows if row["item"] == item)
        for item in range(1, PAIR_COUNT + 1)
    }
    accepted_items = [item for item, counts in by_item.items() if counts["accepted"] >= 2]
    per_rater = {
        rater: sum(row["choice"] == "accepted" for row in rows if row["rater"] == rater)
        for rater in range(1, RATER_COUNT + 1)
    }
    passed = len(accepted_items) >= MIN_ACCEPTED_ITEMS and all(
        n >= MIN_ACCEPTED_PER_RATER for n in per_rater.values()
    )
    return {
        "result": "PASS" if passed else "FAIL",
        "accepted_items": len(accepted_items),
        "total_items": PAIR_COUNT,
        "accepted_item_fraction": len(accepted_items) / PAIR_COUNT,
        "accepted_by_rater": per_rater,
        "thresholds": {
            "accepted_items": MIN_ACCEPTED_ITEMS,
            "accepted_per_rater": MIN_ACCEPTED_PER_RATER,
        },
        "inference": "none; finite 38-pair descriptive gate",
    }


if __name__ == "__main__":
    print(json.dumps(validate(json.load(sys.stdin)), sort_keys=True, indent=2))
