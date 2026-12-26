"""Actual JUnit accounting for advisory cron checkpoints."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/coding-cron-junit.py"
spec = importlib.util.spec_from_file_location("cron_junit", SCRIPT)
junit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(junit)


def report(tmp_path, text):
    path = tmp_path / "results.xml"
    path.write_text(text)
    return path


def test_counts_actual_outcomes(tmp_path):
    path = report(
        tmp_path,
        '<testsuites><testsuite tests="4" failures="1" errors="1" skipped="1">'
        "<testcase/><testcase><failure/></testcase><testcase><error/></testcase>"
        "<testcase><skipped/></testcase></testsuite></testsuites>",
    )
    assert junit.counts_from_junit(path) == {"passed": 1, "failed": 2, "skipped": 1}


@pytest.mark.parametrize(
    "xml",
    [
        "<testsuites/>",
        '<testsuite tests="2"><testcase/></testsuite>',
        '<testsuite errors="1"><testcase/></testsuite>',
        "<testsuite><testcase><failure/><skipped/></testcase></testsuite>",
        "<testsuite><testcase/><error/></testsuite>",
        '<testsuite tests="-1"><testcase/></testsuite>',
        '<testsuite tests="nan"><testcase/></testsuite>',
        "<wrong><testcase/></wrong>",
        '<!DOCTYPE testsuite [<!ENTITY x "test">]><testsuite><testcase/></testsuite>',
        "<testsuite>",
    ],
)
def test_bad_reports_never_become_passes(tmp_path, xml):
    with pytest.raises((ValueError, ET.ParseError)):
        junit.counts_from_junit(report(tmp_path, xml))


def test_oversized_report(tmp_path, monkeypatch):
    monkeypatch.setattr(junit, "MAX_REPORT_BYTES", 8)
    with pytest.raises(ValueError, match="report_too_large"):
        junit.counts_from_junit(report(tmp_path, "<testsuite/>"))


def test_cli_reads_without_writing(tmp_path):
    path = report(tmp_path, "<testsuite><testcase/></testsuite>")
    before = path.read_bytes()
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(path)], capture_output=True, text=True
    )
    assert result.returncode == 0
    assert '"passed": 1' in result.stdout
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(tmp_path / "missing")], capture_output=True, text=True
    )
    assert result.returncode == 2
    assert '"usable": false' in result.stdout


@pytest.mark.parametrize(
    "summary",
    ['tests="2"', 'failures="1"', 'errors="1"', 'skipped="1"'],
)
def test_contradictory_aggregate_counts_are_rejected(tmp_path, summary):
    path = report(
        tmp_path,
        f"<testsuites {summary}><testsuite><testcase/></testsuite></testsuites>",
    )
    with pytest.raises(ValueError, match="inconsistent_suite_counts"):
        junit.counts_from_junit(path)


def test_nested_aggregate_counts_match_all_descendants(tmp_path):
    path = report(
        tmp_path,
        '<testsuites tests="2" failures="1" errors="0" skipped="0">'
        '<testsuites tests="1"><testsuite tests="1"><testcase/></testsuite></testsuites>'
        '<testsuite tests="1" failures="1"><testcase><failure/></testcase></testsuite>'
        "</testsuites>",
    )
    assert junit.counts_from_junit(path) == {"passed": 1, "failed": 1, "skipped": 0}


@pytest.mark.parametrize("outcome", ["failure", "skipped"])
@pytest.mark.parametrize("wrapper", ["{outcome}", "<system-out>{outcome}</system-out>"])
def test_orphan_outcomes_cannot_become_passing_evidence(tmp_path, outcome, wrapper):
    orphan = wrapper.format(outcome=f"<{outcome}/>")
    path = report(tmp_path, f"<testsuite><testcase/>{orphan}</testsuite>")
    with pytest.raises(ValueError, match="orphan_testcase_outcome"):
        junit.counts_from_junit(path)


@pytest.mark.parametrize(
    "xml",
    [
        "<testsuites><testcase/></testsuites>",
        "<testsuite><system-out><testcase/></system-out></testsuite>",
        "<testsuite><testcase><testcase/></testcase></testsuite>",
    ],
)
def test_misplaced_testcases_are_unusable_evidence(tmp_path, xml):
    path = report(tmp_path, xml)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="invalid_testcase_parent"):
        junit.counts_from_junit(path)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(path)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 2, result.stdout + result.stderr
    assert json.loads(result.stdout) == {"error": "ValueError", "usable": False}
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "xml",
    [
        "<testsuite><system-out><testsuite><testcase/></testsuite></system-out></testsuite>",
        "<testsuite><testcase><testsuite><testcase/></testsuite></testcase></testsuite>",
        "<testsuites><properties><testsuites><testsuite><testcase/></testsuite>"
        "</testsuites></properties></testsuites>",
    ],
)
def test_misplaced_suites_are_unusable_evidence(tmp_path, xml):
    path = report(tmp_path, xml)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="invalid_suite_parent"):
        junit.counts_from_junit(path)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(path)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 2, result.stdout + result.stderr
    assert json.loads(result.stdout) == {"error": "ValueError", "usable": False}
    assert path.read_bytes() == before


@pytest.mark.parametrize("outcome", ["failure", "error", "skipped"])
def test_namespaced_outcomes_are_unusable_evidence(tmp_path, outcome):
    path = report(
        tmp_path,
        f'<testsuite xmlns:j="urn:junit"><testcase><j:{outcome}/></testcase></testsuite>',
    )
    before = path.read_bytes()
    with pytest.raises(ValueError, match="unsupported_junit_namespace"):
        junit.counts_from_junit(path)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(path)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 2, result.stdout + result.stderr
    assert json.loads(result.stdout) == {"error": "ValueError", "usable": False}
    assert path.read_bytes() == before


def test_unknown_xml_encoding_is_unusable_evidence(tmp_path):
    path = report(
        tmp_path,
        '<?xml version="1.0" encoding="not-a-codec"?><testsuite><testcase/></testsuite>',
    )
    before = path.read_bytes()
    with pytest.raises(ValueError, match="unsupported_xml_encoding"):
        junit.counts_from_junit(path)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(path)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 2, result.stdout + result.stderr
    assert json.loads(result.stdout) == {"error": "ValueError", "usable": False}
    assert result.stderr == ""
    assert path.read_bytes() == before
