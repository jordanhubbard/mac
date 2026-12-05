import gzip
import importlib.util
import io
import json
import subprocess
import tarfile
from pathlib import Path


def test_inventory_includes_archived_instruction_text_and_exact_sizes(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts/audit-agent-text.py"
    spec = importlib.util.spec_from_file_location("agent_text_inventory", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    root_text = b"Preserve unrelated work.\n"
    (repo / "AGENTS.md").write_bytes(root_text)
    archived = b"Never publish a token.\n"
    with tarfile.open(repo / "tools.tar.gz", "w:gz") as archive:
        item = tarfile.TarInfo("nested/SKILL.md")
        item.size = len(archived)
        archive.addfile(item, io.BytesIO(archived))
    subprocess.run(["git", "-C", str(repo), "add", "AGENTS.md", "tools.tar.gz"], check=True)
    output = tmp_path / "inventory"
    module.inventory(repo, output)
    data = json.loads(gzip.decompress((output / "inventory.json.gz").read_bytes()))
    files = {row["path"]: row for row in data["files"]}
    assert files["AGENTS.md"]["bytes"] == len(root_text)
    assert files["tools.tar.gz::nested/SKILL.md"]["bytes"] == len(archived)
    assert files["tools.tar.gz::nested/SKILL.md"]["archive"] == "tools.tar.gz"
    assert any(
        row["classification"] == "mechanically_enforceable" and "Never publish" in row["text"]
        for row in data["claims"]
    )
