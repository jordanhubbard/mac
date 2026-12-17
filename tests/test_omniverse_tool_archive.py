"""Preserve tool implementation while removing unmeasured prompt payloads."""

import hashlib
import json
import subprocess
import tarfile
from pathlib import Path


def test_tool_archive_keeps_every_declared_file_without_agent_prompts(tmp_path):
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root / "deploy/tools/omniverse-tools.manifest.json").read_text())
    declared = {item["path"]: item for item in manifest["files"]}
    actual = {}
    python_count = shell_count = 0
    with tarfile.open(root / "deploy/tools/omniverse-tools.tar.gz") as archive:
        for item in archive:
            if not item.isfile():
                continue
            data = archive.extractfile(item).read()
            assert Path(item.name).name != "SKILL.md"
            actual[item.name] = {
                "path": item.name,
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
            if item.name.endswith(".py"):
                compile(data, item.name, "exec")
                python_count += 1
            if item.name.endswith(".sh"):
                script = tmp_path / str(shell_count)
                script.write_bytes(data)
                subprocess.run(["bash", "-n", str(script)], check=True, capture_output=True)
                shell_count += 1
    assert actual == declared
    assert python_count == 66 and shell_count == 30
