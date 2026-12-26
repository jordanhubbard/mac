"""Read-only bootstrap planning, not a replacement for the contract gate."""

import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/coding-cron-checkpoint.py"
spec = importlib.util.spec_from_file_location("cron_checkpoint", SCRIPT)
planner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(planner)


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.context = {
            "head": "a" * 40,
            "command": ["scripts/run-contract-tests.sh", "tests/a.py"],
            "environment": {
                "class": "hermetic",
                "capabilities": {"postgres": False, "pgvector": False},
            },
            "peer_request": "",
        }
        self.request = {"context": copy.deepcopy(self.context), "clean": True}
        self.checkpoint = {
            "verification": {
                "context": copy.deepcopy(self.context),
                "clean": True,
                "counts": {"passed": 10, "failed": 0, "skipped": 2},
                "artifact": "artifact://tests/run.log",
            },
            "escalations": [],
        }

    def test_reuse_preserves_counts_scope_and_holds(self):
        result = planner.plan(self.request, self.checkpoint)
        self.assertTrue(result["reuse_verification"])
        self.assertEqual(result["counts"], {"passed": 10, "failed": 0, "skipped": 2})
        self.assertFalse(result["database_capabilities"]["postgres"])
        self.assertEqual(result["evidence_scope"], "same_command_and_environment_only")
        self.assertTrue(result["merge_gate_required"])
        self.assertTrue(result["dispatch_holds_unchanged"])

    def test_every_invalidation_dimension(self):
        for key, value in [
            ("head", "b" * 40),
            ("command", ["pytest"]),
            ("peer_request", "please-rerun"),
        ]:
            with self.subTest(key=key):
                request = copy.deepcopy(self.request)
                request["context"][key] = value
                self.assertFalse(planner.plan(request, self.checkpoint)["reuse_verification"])
        for environment in [
            {"class": "integration", "capabilities": {"postgres": False, "pgvector": False}},
            {"class": "hermetic", "capabilities": {"postgres": True, "pgvector": False}},
            {"class": "hermetic", "capabilities": {"postgres": True, "pgvector": True}},
            {
                "class": "hermetic",
                "capabilities": {"postgres": False, "pgvector": False, "docker": True},
            },
        ]:
            with self.subTest(environment=environment):
                request = copy.deepcopy(self.request)
                request["context"]["environment"] = environment
                self.assertFalse(planner.plan(request, self.checkpoint)["reuse_verification"])

    def test_invalid_contexts_never_reuse(self):
        for key, value in [
            ("head", "short"),
            ("command", "pytest"),
            ("command", []),
            ("peer_request", None),
            ("environment", []),
            ("environment", {"class": "x", "capabilities": {"postgres": False, "pgvector": True}}),
            ("environment", {"class": "x", "capabilities": {"postgres": "yes", "pgvector": False}}),
        ]:
            with self.subTest(key=key, value=value):
                request = copy.deepcopy(self.request)
                request["context"][key] = value
                self.assertFalse(planner.plan(request, self.checkpoint)["reuse_verification"])

    def test_unusable_evidence_fails_closed(self):
        for key, value in [
            ("clean", False),
            ("artifact", ""),
            ("counts", {"passed": 0, "failed": 0, "skipped": 4}),
            ("counts", {"passed": 1, "failed": 1, "skipped": 0}),
            ("counts", {"passed": True, "failed": 0, "skipped": 0}),
            ("counts", {"passed": 1, "failed": 0, "skipped": -1}),
        ]:
            with self.subTest(key=key, value=value):
                checkpoint = copy.deepcopy(self.checkpoint)
                checkpoint["verification"][key] = value
                self.assertFalse(planner.plan(self.request, checkpoint)["reuse_verification"])
        self.request["clean"] = False
        self.assertFalse(planner.plan(self.request, self.checkpoint)["reuse_verification"])

    def test_escalations_require_canonical_peer_and_confirmed_send(self):
        escalation = {"peer": "agent_rocky", "blocker": "held", "question": "scope?"}
        self.request["escalation"] = escalation
        self.assertEqual(planner.plan(self.request, self.checkpoint)["escalation"], "send")
        record = {"request": copy.deepcopy(escalation), "context": self.context, "sent": False}
        self.checkpoint["escalations"] = [record]
        self.assertEqual(planner.plan(self.request, self.checkpoint)["escalation"], "send")
        record["sent"] = True
        self.assertEqual(
            planner.plan(self.request, self.checkpoint)["escalation"], "suppress_unchanged"
        )
        self.request["context"]["peer_request"] = "new-request"
        self.assertEqual(planner.plan(self.request, self.checkpoint)["escalation"], "send")
        for peer in ("rocky", "bullwinkle", "unknown", None, ["agent_rocky"]):
            with self.subTest(peer=peer):
                self.request["escalation"]["peer"] = peer
                self.assertEqual(
                    planner.plan(self.request, self.checkpoint)["escalation"],
                    "invalid_peer_or_request",
                )

    def test_changed_escalation_and_all_fleet_identities(self):
        original = {"peer": "agent_rocky", "blocker": "held", "question": "scope?"}
        self.checkpoint["escalations"] = [
            {"sent": True, "context": self.context, "request": original}
        ]
        for key, value in [
            ("blocker", "new-blocker"),
            ("question", "new-question"),
            ("peer", "agent_bullwinkle"),
        ]:
            with self.subTest(key=key):
                self.request["escalation"] = {**original, key: value}
                self.assertEqual(planner.plan(self.request, self.checkpoint)["escalation"], "send")
        for peer in planner.PEERS:
            self.assertTrue(planner.valid_escalation({**original, "peer": peer}))

    def test_malformed_inputs_and_no_mutation(self):
        before = copy.deepcopy((self.request, self.checkpoint))
        planner.plan(self.request, self.checkpoint)
        self.assertEqual((self.request, self.checkpoint), before)
        for value in (None, [], {}, {"context": []}):
            self.assertFalse(planner.plan(value, None)["reuse_verification"])
        for value in (None, [], {"verification": []}, {"escalations": [None]}):
            self.assertFalse(planner.plan(self.request, value)["reuse_verification"])

    def test_bounded_parseable_output(self):
        self.checkpoint["escalations"] = [
            {
                "sent": True,
                "context": self.context,
                "request": {"peer": "agent_rocky", "blocker": "界" * 2000, "question": "q" * 2000},
            }
            for _ in range(100)
        ]
        output = planner.render(planner.plan(self.request, self.checkpoint))
        self.assertLessEqual(len(output), 6000)
        self.assertEqual(len(json.loads(output)["prior_escalations"]), 3)
        self.assertFalse(
            json.loads(planner.render({"oversized": "x" * 7000}))["reuse_verification"]
        )

    def test_cli_output_bound_rejection_returns_nonzero(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            request = root / "request.json"
            checkpoint = root / "checkpoint.json"
            request.write_text(json.dumps(self.request))
            # JSON escaping expands valid artifact text beyond the output budget.
            self.checkpoint["verification"]["artifact"] = chr(1) * 1000
            checkpoint.write_text(json.dumps(self.checkpoint))
            before = {p: p.read_bytes() for p in (request, checkpoint)}
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--request",
                    str(request),
                    "--checkpoint",
                    str(checkpoint),
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )
            output = json.loads(result.stdout)
            self.assertEqual(output["reason"], "output_too_large")
            self.assertFalse(output["reuse_verification"])
            self.assertTrue(output["merge_gate_required"])
            self.assertTrue(output["dispatch_holds_unchanged"])
            self.assertLessEqual(len(result.stdout.strip()), planner.MAX_OUTPUT)
            self.assertEqual(result.stderr, "")
            self.assertEqual(before, {p: p.read_bytes() for p in before})
            self.assertEqual(result.returncode, 10, result.stdout)

    def test_cli_read_only_and_missing_corrupt_or_oversized_checkpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            request = root / "request.json"
            checkpoint = root / "checkpoint.json"
            request.write_text(json.dumps(self.request))
            command = [
                sys.executable,
                str(SCRIPT),
                "--request",
                str(request),
                "--checkpoint",
                str(checkpoint),
            ]
            for data in (None, "{", "x" * (planner.MAX_INPUT + 1), json.dumps(self.checkpoint)):
                if data is not None:
                    checkpoint.write_text(data)
                before = {p.name: p.read_bytes() for p in root.iterdir()}
                result = subprocess.run(command, capture_output=True, text=True)
                self.assertEqual(
                    result.returncode, 0 if data == json.dumps(self.checkpoint) else 10
                )
                self.assertLessEqual(len(result.stdout.strip()), 6000)
                json.loads(result.stdout)
                self.assertEqual(before, {p.name: p.read_bytes() for p in root.iterdir()})


if __name__ == "__main__":
    unittest.main()
