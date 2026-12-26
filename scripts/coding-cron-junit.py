#!/usr/bin/env python3
"""Convert bounded pytest JUnit evidence to planner counts, never to authority.

Run only against a report produced by the completed test command. Counts alone
are not proof of a clean worktree, exit status, environment, or artifact identity.
No checkpoint or live configuration is written.
"""

import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

MAX_REPORT_BYTES = 8_000_000


def counts_from_junit(path):
    """Count actual testcase outcomes; reject inconsistent summary-only reports."""
    with Path(path).open("rb") as stream:
        raw = stream.read(MAX_REPORT_BYTES + 1)
    if len(raw) > MAX_REPORT_BYTES:
        raise ValueError("report_too_large")
    # ElementTree expands internal entities. JUnit needs neither DTD nor entities.
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper() or b"\x00" in raw:
        raise ValueError("unsupported_xml_declaration_or_encoding")
    try:
        root = ET.fromstring(raw)
    except LookupError as exc:
        raise ValueError("unsupported_xml_encoding") from exc
    if root.tag not in {"testsuite", "testsuites"}:
        raise ValueError("invalid_junit_root")
    # This parser supports unnamespaced JUnit only; never silently ignore outcomes.
    if any(element.tag.startswith("{") for element in root.iter()):
        raise ValueError("unsupported_junit_namespace")
    counts = {"passed": 0, "failed": 0, "skipped": 0}
    cases = list(root.iter("testcase"))
    if not cases:
        raise ValueError("empty_or_collection_error_report")
    for parent in root.iter():
        if parent.tag not in {"testsuite", "testsuites"} and any(
            child.tag in {"testsuite", "testsuites"} for child in parent
        ):
            raise ValueError("invalid_suite_parent")
        if parent.tag != "testsuite" and any(child.tag == "testcase" for child in parent):
            raise ValueError("invalid_testcase_parent")
    for case in cases:
        outcomes = [child.tag for child in case if child.tag in {"failure", "error", "skipped"}]
        if len(outcomes) > 1:
            raise ValueError("ambiguous_testcase")
        outcome = outcomes[0] if outcomes else "passed"
        key = "failed" if outcome in {"failure", "error"} else outcome
        counts[key] += 1
    # Collection errors can appear directly on a suite, not inside a testcase.
    nested_errors = sum(1 for case in cases for child in case if child.tag == "error")
    if sum(1 for _ in root.iter("error")) != nested_errors:
        raise ValueError("suite_collection_error")
    # Malformed suite or nested output elements must not hide non-pass outcomes.
    for tag in ("failure", "skipped"):
        direct = sum(1 for case in cases for child in case if child.tag == tag)
        if sum(1 for _ in root.iter(tag)) != direct:
            raise ValueError("orphan_testcase_outcome")
    # Aggregate testsuites counters are evidence too, not decorative metadata.
    for suite in root.iter():
        if suite.tag not in {"testsuite", "testsuites"}:
            continue
        suite_cases = list(suite.iter("testcase"))
        actual = {
            "tests": len(suite_cases),
            "failures": sum(case.find("failure") is not None for case in suite_cases),
            "errors": sum(case.find("error") is not None for case in suite_cases),
            "skipped": sum(case.find("skipped") is not None for case in suite_cases),
        }
        for key, value in actual.items():
            if key in suite.attrib and int(suite.attrib[key]) != value:
                raise ValueError("inconsistent_suite_counts")
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    try:
        result = {"counts": counts_from_junit(args.report)}
    except (OSError, ValueError, ET.ParseError) as exc:
        print(json.dumps({"error": type(exc).__name__, "usable": False}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
