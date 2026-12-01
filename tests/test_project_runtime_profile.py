from __future__ import annotations

import json
from pathlib import Path

import pytest

from mac.executor_sandbox import _task_runtime_profile_create_argv, _task_runtime_profile_image_ref
from mac.services import _normalize_repository_contract, verify_unpublished_repository


IMAGE = "ghcr.io/jordanhubbard/mac-openshell-runtime@sha256:" + "a" * 64
REPOSITORY = "git@github.com:example/webmux.git"


def _task(image: str = IMAGE, repository: str = REPOSITORY) -> dict:
    return {
        "metadata": {
            "execution_contract": {
                "repository_contract": {
                    "project": "webmux",
                    "canonical_remote_url": repository,
                    "runtime_profile": {
                        "name": "webmux-v1",
                        "image_ref": image,
                        "provenance": ".mac/runtime-profile.json",
                    },
                }
            }
        }
    }


@pytest.fixture()
def approved_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    registry = tmp_path / "profiles.json"
    registry.write_text(
        json.dumps(
            {
                "profiles": {
                    "webmux-v1": {
                        "image_ref": IMAGE,
                        "provenance": ".mac/runtime-profile.json",
                        "project": "webmux",
                        "repository": REPOSITORY,
                    }
                }
            }
        )
    )
    monkeypatch.setenv("MAC_OPENSHELL_PROJECT_RUNTIME_PROFILES", str(registry))
    return registry


def test_project_profile_replaces_only_managed_runtime_image(approved_profile: Path) -> None:
    result = _task_runtime_profile_create_argv(
        _task(), ["--cpu", "8", "--from", "old-image", "--memory", "16GiB"]
    )
    assert result == ["--cpu", "8", "--from", IMAGE, "--memory", "16GiB"]


def test_project_profile_requires_immutable_approved_repository() -> None:
    with pytest.raises(RuntimeError, match="immutable"):
        _task_runtime_profile_image_ref(_task("example.invalid/webmux:latest"))


def test_project_profile_requires_deployment_admission(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("MAC_OPENSHELL_PROJECT_RUNTIME_PROFILES", str(tmp_path / "missing.json"))
    with pytest.raises(RuntimeError, match="not admitted"):
        _task_runtime_profile_image_ref(_task())


def test_profile_admission_is_bound_to_repository(approved_profile: Path) -> None:
    with pytest.raises(RuntimeError, match="approved identity"):
        _task_runtime_profile_image_ref(_task(repository="git@github.com:example/other.git"))


def test_ordinary_task_keeps_managed_runtime_without_profile() -> None:
    source = ["--from", "managed-image", "--cpu", "2"]
    assert _task_runtime_profile_create_argv({"metadata": {}}, source) is source


def test_repository_contract_preserves_runtime_profile() -> None:
    contract = _normalize_repository_contract(
        {
            "schema": "mac.repository_contract.v1",
            "project": "webmux",
            "canonical_remote_url": REPOSITORY,
            "platforms": ["linux"],
            "runtime_profile": {
                "name": "webmux-v1",
                "image_ref": IMAGE,
                "provenance": ".mac/runtime-profile.json",
            },
            "toolchain": {"required_commands": ["node", "go", "gcc", "tmux"]},
            "bootstrap": {"command": "scripts/bootstrap-toolchain.sh", "creates": [".tools"]},
            "test": {"command": "make test"},
            "evidence": {"required": ["repo.head_sha"]},
        },
        ".mac/project.yaml",
    )
    assert contract["runtime_profile"]["image_ref"] == IMAGE


def test_final_verifier_selects_the_same_admitted_profile(
    tmp_path: Path, approved_profile: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = tmp_path / "repo"
    (repository / ".mac").mkdir(parents=True)
    (repository / ".mac" / "project.yaml").write_text(
        "\n".join(
            [
                "schema: mac.repository_contract.v1",
                "project: webmux",
                f"canonical_remote_url: {REPOSITORY}",
                "platforms: [linux]",
                "runtime_profile:",
                "  name: webmux-v1",
                f"  image_ref: {IMAGE}",
                "  provenance: .mac/runtime-profile.json",
                "toolchain:",
                "  required_commands: [node, go, gcc, tmux]",
                "bootstrap:",
                "  command: make bootstrap",
                "  creates: [.tools]",
                "test:",
                "  command: make test",
                "evidence:",
                "  required: [repo.head_sha]",
            ]
        )
    )
    calls: list[str] = []

    def fake_git(argv, **kwargs):
        if "status" in argv:
            return ""
        if argv[-1] == "HEAD":
            return "a" * 40
        if argv[-1] == "HEAD^{tree}":
            return "b" * 40
        raise AssertionError(argv)

    monkeypatch.setattr("mac.services.subprocess.check_output", fake_git)
    monkeypatch.setattr(
        "mac.services.run_repository_contract_test_in_openshell",
        lambda *args, runtime_image="", verifier_identity=None, **kwargs: (
            verifier_identity.update(
                execution_attempted=True, execution_environment="openshell_sandbox"
            )
            or calls.append(runtime_image)
            or 0,
            "pass",
        ),
    )

    result = verify_unpublished_repository(repository, "make test", allow_untracked=True)

    assert result["returncode"] == 0, result
    assert calls == [IMAGE]
