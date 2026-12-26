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


def test_counts_real_pytest_junit_report(tmp_path):
    suite = tmp_path / "test_outcomes.py"
    suite.write_text(
        "import pytest\n"
        "def test_pass():\n    pass\n"
        "def test_fail():\n    assert False\n"
        "@pytest.mark.skip(reason='fixture skip')\n"
        "def test_skip():\n    pass\n"
        "@pytest.fixture\ndef broken():\n    raise RuntimeError('fixture setup error')\n"
        "def test_error(broken):\n    pass\n"
    )
    path = tmp_path / "actual.xml"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(suite),
            "-q",
            "-o",
            "addopts=",
            "--confcutdir",
            str(tmp_path),
            f"--junitxml={path}",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert junit.counts_from_junit(path) == {"passed": 1, "failed": 2, "skipped": 1}


def test_counts_real_pytest_expected_failure_outcomes(tmp_path):
    suite = tmp_path / "test_expected_outcomes.py"
    suite.write_text(
        'import pytest\n@pytest.mark.xfail(reason="expected failure")\ndef test_xfail():\n    assert False\n@pytest.mark.xfail(reason="unexpected pass")\ndef test_xpass():\n    pass\n@pytest.mark.xfail(strict=True, reason="strict unexpected pass")\ndef test_strict_xpass():\n    pass\n'
    )
    path = tmp_path / "expected.xml"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(suite),
            "-q",
            "-o",
            "addopts=",
            "--confcutdir",
            str(tmp_path),
            f"--junitxml={path}",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert junit.counts_from_junit(path) == {"passed": 1, "failed": 1, "skipped": 1}


def test_counts_real_pytest_collection_error(tmp_path):
    suite = tmp_path / "test_collection_error.py"
    suite.write_text("raise RuntimeError('fixture collection error')\n")
    path = tmp_path / "collection.xml"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(suite),
            "-q",
            "-o",
            "addopts=",
            "--confcutdir",
            str(tmp_path),
            f"--junitxml={path}",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 2, result.stdout + result.stderr
    assert junit.counts_from_junit(path) == {"passed": 0, "failed": 1, "skipped": 0}


@pytest.mark.parametrize("body", ["pass", "assert False"])
def test_real_pytest_teardown_errors_never_become_passes(tmp_path, body):
    suite = tmp_path / "test_teardown_error.py"
    suite.write_text(
        "import pytest\n"
        "@pytest.fixture\ndef cleanup():\n    yield\n"
        "    raise RuntimeError('fixture teardown error')\n"
        f"def test_body(cleanup):\n    {body}\n"
    )
    path = tmp_path / "teardown.xml"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(suite),
            "-q",
            "-o",
            "addopts=",
            "--confcutdir",
            str(tmp_path),
            f"--junitxml={path}",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    # Pytest teardown reports can disagree with testcase cardinality in
    # either direction. Unsupported accounting must fail closed.
    with pytest.raises(ValueError, match="inconsistent_suite_counts"):
        junit.counts_from_junit(path)


def test_real_pytest_empty_collection_is_unusable_evidence(tmp_path):
    suite = tmp_path / "test_empty.py"
    suite.write_text("# No collected tests is not passing evidence.\n")
    path = tmp_path / "empty.xml"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(suite),
            "-q",
            "-o",
            "addopts=",
            "--confcutdir",
            str(tmp_path),
            f"--junitxml={path}",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 5, result.stdout + result.stderr
    with pytest.raises(ValueError, match="empty_or_collection_error_report"):
        junit.counts_from_junit(path)
    parsed = subprocess.run(
        [sys.executable, str(SCRIPT), str(path)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert parsed.returncode == 2, parsed.stdout + parsed.stderr
    assert json.loads(parsed.stdout) == {"error": "ValueError", "usable": False}


@pytest.mark.parametrize(
    ("body", "expected_counts", "reuse"),
    [
        ("pass", {"passed": 1, "failed": 0, "skipped": 1}, True),
        ("assert False", {"passed": 0, "failed": 1, "skipped": 1}, False),
        ("pytest.skip()", {"passed": 0, "failed": 0, "skipped": 2}, False),
    ],
)
def test_real_report_to_checkpoint_reuse(tmp_path, body, expected_counts, reuse):
    suite = tmp_path / "test_checkpoint_outcomes.py"
    suite.write_text(
        "import pytest\n"
        f"def test_body():\n    {body}\n"
        "@pytest.mark.skip(reason='fixture skip')\ndef test_skip():\n    pass\n"
    )
    path = tmp_path / "checkpoint.xml"
    command = [
        sys.executable,
        "-m",
        "pytest",
        str(suite),
        "-q",
        "-o",
        "addopts=",
        "--confcutdir",
        str(tmp_path),
        f"--junitxml={path}",
    ]
    tested = subprocess.run(
        command,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert tested.returncode == (1 if expected_counts["failed"] else 0), (
        tested.stdout + tested.stderr
    )
    parsed = subprocess.run(
        [sys.executable, str(SCRIPT), str(path)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert parsed.returncode == 0, parsed.stdout + parsed.stderr
    counts = json.loads(parsed.stdout)["counts"]
    assert counts == expected_counts
    context = {
        "head": "a" * 40,
        "command": command,
        "environment": {
            "class": "hermetic",
            "capabilities": {"postgres": False, "pgvector": False},
        },
        "peer_request": "",
    }
    request = tmp_path / "request.json"
    request.write_text(json.dumps({"context": context, "clean": True}))
    checkpoint = tmp_path / "checkpoint.json"
    checkpoint.write_text(
        json.dumps(
            {
                "verification": {
                    "context": context,
                    "clean": True,
                    "counts": counts,
                    "artifact": str(path),
                },
                "escalations": [],
            }
        )
    )
    before = {p: p.read_bytes() for p in (path, request, checkpoint)}
    planner_script = SCRIPT.with_name("coding-cron-checkpoint.py")
    planned = subprocess.run(
        [
            sys.executable,
            str(planner_script),
            "--request",
            str(request),
            "--checkpoint",
            str(checkpoint),
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert planned.returncode == (0 if reuse else 10), planned.stdout + planned.stderr
    result = json.loads(planned.stdout)
    assert result["reuse_verification"] is reuse
    assert result["merge_gate_required"] is True
    assert result["dispatch_holds_unchanged"] is True
    assert result["reason"] == ("exact_context" if reuse else "failed_or_empty_verification")
    assert before == {p: p.read_bytes() for p in before}


def test_real_pytest_failfast_counts_only_executed_cases(tmp_path):
    suite = tmp_path / "test_failfast.py"
    suite.write_text(
        "import pytest\n"
        "def test_first_pass():\n    pass\n"
        "def test_second_fail():\n    assert False\n"
        "def test_unexecuted_pass():\n    pass\n"
        "@pytest.mark.skip(reason='unexecuted skip')\n"
        "def test_unexecuted_skip():\n    pass\n"
    )
    path = tmp_path / "failfast.xml"
    tested = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(suite),
            "-q",
            "-o",
            "addopts=",
            "--confcutdir",
            str(tmp_path),
            "--maxfail=1",
            f"--junitxml={path}",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert tested.returncode == 1, tested.stdout + tested.stderr
    assert junit.counts_from_junit(path) == {"passed": 1, "failed": 1, "skipped": 0}
    cases = list(ET.parse(path).getroot().iter("testcase"))
    assert [case.attrib["name"] for case in cases] == [
        "test_first_pass",
        "test_second_fail",
    ]
    before = path.read_bytes()
    parsed = subprocess.run(
        [sys.executable, str(SCRIPT), str(path)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert parsed.returncode == 0, parsed.stdout + parsed.stderr
    assert json.loads(parsed.stdout) == {"counts": {"passed": 1, "failed": 1, "skipped": 0}}
    assert path.read_bytes() == before


@pytest.mark.parametrize("family", ["xunit1", "xunit2"])
def test_real_pytest_junit_families_ignore_markup_in_captured_output(tmp_path, family):
    suite = tmp_path / "test_markup.py"
    suite.write_text(
        "def test_pass():\n"
        '    print("<failure/><error/><skipped/>")\n'
        "def test_fail():\n"
        '    assert False, "<testcase/> is literal text"\n'
    )
    path = tmp_path / "markup.xml"
    tested = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(suite),
            "-q",
            "-o",
            "addopts=",
            "-o",
            f"junit_family={family}",
            "-o",
            "junit_logging=all",
            "--confcutdir",
            str(tmp_path),
            f"--junitxml={path}",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert tested.returncode == 1, tested.stdout + tested.stderr
    raw = path.read_bytes()
    # Both producers escape XML-looking diagnostics. Count structure, not text.
    assert b"&lt;failure/&gt;&lt;error/&gt;&lt;skipped/&gt;" in raw
    assert b"&lt;testcase/&gt;" in raw
    assert junit.counts_from_junit(path) == {"passed": 1, "failed": 1, "skipped": 0}
    assert path.read_bytes() == raw


def test_real_unittest_outcomes_via_pytest_junit(tmp_path):
    suite = tmp_path / "test_unittest_outcomes.py"
    suite.write_text(
        "import unittest\n"
        "class Outcomes(unittest.TestCase):\n"
        "    def test_pass(self):\n        pass\n"
        "    @unittest.expectedFailure\n"
        "    def test_expected_failure(self):\n        self.fail('expected')\n"
        "    @unittest.expectedFailure\n"
        "    def test_unexpected_success(self):\n        pass\n"
        "    @unittest.skip('fixture skip')\n"
        "    def test_skip(self):\n        pass\n"
    )
    path = tmp_path / "unittest.xml"
    tested = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(suite),
            "-q",
            "-o",
            "addopts=",
            "--confcutdir",
            str(tmp_path),
            f"--junitxml={path}",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert tested.returncode == 1, tested.stdout + tested.stderr
    before = path.read_bytes()
    assert junit.counts_from_junit(path) == {"passed": 1, "failed": 1, "skipped": 2}
    parsed = subprocess.run(
        [sys.executable, str(SCRIPT), str(path)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert parsed.returncode == 0, parsed.stdout + parsed.stderr
    assert json.loads(parsed.stdout) == {"counts": {"passed": 1, "failed": 1, "skipped": 2}}
    assert path.read_bytes() == before


def test_real_xdist_junit_counts_each_worker_outcome_once(tmp_path):
    suite = tmp_path / "test_worker_outcomes.py"
    suite.write_text(
        "import pytest\n"
        "def test_pass():\n    pass\n"
        "def test_fail():\n    assert False\n"
        "@pytest.mark.skip(reason='worker skip')\n"
        "def test_skip():\n    pass\n"
        "@pytest.fixture\ndef broken():\n    raise RuntimeError('worker setup error')\n"
        "def test_error(broken):\n    pass\n"
    )
    path = tmp_path / "workers.xml"
    tested = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(suite),
            "-q",
            "-o",
            "addopts=",
            "-n",
            "2",
            "--confcutdir",
            str(tmp_path),
            f"--junitxml={path}",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert tested.returncode == 1, tested.stdout + tested.stderr
    assert "[gw0]" in tested.stdout and "[gw1]" in tested.stdout, tested.stdout
    raw = path.read_bytes()
    cases = list(ET.fromstring(raw).iter("testcase"))
    assert sorted(case.attrib["name"] for case in cases) == [
        "test_error",
        "test_fail",
        "test_pass",
        "test_skip",
    ]
    assert junit.counts_from_junit(path) == {"passed": 1, "failed": 2, "skipped": 1}
    parsed = subprocess.run(
        [sys.executable, str(SCRIPT), str(path)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert parsed.returncode == 0, parsed.stdout + parsed.stderr
    assert json.loads(parsed.stdout) == {"counts": {"passed": 1, "failed": 2, "skipped": 1}}
    assert path.read_bytes() == raw


def test_real_pytest_deselected_cases_are_not_checkpoint_evidence(tmp_path):
    suite = tmp_path / "test_selection.py"
    suite.write_text(
        "def test_selected():\n    pass\ndef test_deselected_failure():\n    assert False\n"
    )
    path = tmp_path / "selected.xml"
    tested = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(suite),
            "-q",
            "-o",
            "addopts=",
            "--confcutdir",
            str(tmp_path),
            "-k",
            "test_selected",
            f"--junitxml={path}",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert tested.returncode == 0, tested.stdout + tested.stderr
    assert "1 deselected" in tested.stdout
    raw = path.read_bytes()
    cases = list(ET.fromstring(raw).iter("testcase"))
    assert [case.attrib["name"] for case in cases] == ["test_selected"]
    assert junit.counts_from_junit(path) == {"passed": 1, "failed": 0, "skipped": 0}
    parsed = subprocess.run(
        [sys.executable, str(SCRIPT), str(path)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert parsed.returncode == 0, parsed.stdout + parsed.stderr
    assert json.loads(parsed.stdout) == {"counts": {"passed": 1, "failed": 0, "skipped": 0}}
    assert path.read_bytes() == raw
