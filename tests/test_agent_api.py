import json
import subprocess
import sys
from pathlib import Path


def test_live_cli_contract_exposes_real_paths_and_flags():
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, str(root / "scripts/agent-api.py")],
        text=True,
        capture_output=True,
        check=True,
    )
    document = json.loads(result.stdout)
    commands = {tuple(item["path"]): item for item in document["commands"]}
    assert document["schema"] == "mac.cli.arguments.v1"
    assert ("admin", "client", "renew-if-due") in commands
    assert ("dispatch", "tick") not in commands
    flags = {f for arg in commands[("task", "create")]["arguments"] for f in arg["flags"]}
    assert {"--description-file", "--metadata-file", "--no-dispatch"} <= flags
    assert ("project", "activate") in commands
