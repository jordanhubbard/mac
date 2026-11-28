"""Pure filename controls and actual identity-guard integration on a temporary repo.

Matching paper files are excluded in full, including body/citations. Filename
scope does not authenticate genre; ordinary docs outside it remain guarded.
"""

from types import SimpleNamespace

import pytest

from tests import test_docs_no_operator_identity as guard


@pytest.mark.parametrize(
    "relative",
    [
        "docs/investigations/fact-aging-paper.tex",
        "docs/investigations/multi-turn-identity-coherence-paper.tex",
        "docs/investigations/a-paper.tex",
        "docs/investigations/Study-paper.tex",
    ],
)
def test_immediate_paper_source_with_nonempty_prefix_matches(relative):
    assert guard._is_scholarly_paper_source(relative) is True


@pytest.mark.parametrize(
    "relative",
    [
        "docs/investigations/-paper.tex",
        "docs/investigations/paper.tex",
        "docs/investigations/notes_paper.tex",
        "docs/investigations/nested/study-paper.tex",
        "docs/investigations/nested/../study-paper.tex",
        "docs/runbooks/study-paper.tex",
        "docs/investigations/operations-runbook.tex",
        "docs/investigations/operations-runbook.md",
        "docs/investigations/study-paper.tex.bak",
        "docs/investigations/study-paper.tex~",
        "docs/investigations/study-paper.tex/backup",
        "skills/team/study-paper.tex",
        "deploy/skills/study-paper.tex",
        "deploy/study-paper.tex",
        "study-paper.tex",
        "/docs/investigations/study-paper.tex",
        "Docs/investigations/study-paper.tex",
        "docs/Investigations/study-paper.tex",
        "docs/investigations/study-Paper.tex",
        "docs/investigations/study-paper.TEX",
        "docs/investigations/study-paper.TeX",
        r"docs\investigations\study-paper.tex",
    ],
)
def test_other_paths_do_not_gain_a_paper_exception(relative):
    assert guard._is_scholarly_paper_source(relative) is False


def tracked_repo(tmp_path, monkeypatch, files):
    for relative, content in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    monkeypatch.setattr(guard, "ROOT", tmp_path)

    def git_ls_files(argv, *, cwd, capture_output, text, check):
        assert argv == ["git", "ls-files"]
        assert cwd == tmp_path and capture_output and text and check
        return SimpleNamespace(stdout="\n".join(files) + "\n")

    monkeypatch.setattr(guard, "subprocess", SimpleNamespace(run=git_ls_files))


def test_actual_guard_exempts_whole_paper_and_retains_legacy_exceptions(tmp_path, monkeypatch):
    tracked_repo(
        tmp_path,
        monkeypatch,
        {
            "docs/guide.md": "# Generic fleet\nUse worker-1 on the hub.\n",
            "docs/investigations/new-result-paper.tex": (
                "\\author{Rocky and Bullwinkle}\n"
                "The BODY mentions Natasha; citations also mention Rocky.\n"
            ),
            "docs/investigations/arxiv-paper-v0.md": "Legacy draft by Natasha.\n",
            "docs/investigations/arxiv-submission.tex": "Legacy submission by Bullwinkle.\n",
        },
    )
    # Invoke the ACTUAL guard, not a copy of its matching/scanning logic. The
    # ordinary guide remains scanned, so this cannot pass via an empty scan.
    guard.test_docs_carry_no_operator_identity()
    assert guard._scanned_files() == [(tmp_path / "docs/guide.md").resolve()]


@pytest.mark.parametrize(
    "ordinary",
    [
        "docs/ordinary.md",
        "docs/investigations/operations-runbook.md",
        "docs/runbooks/operations-paper.tex",
        "docs/investigations/nested/operations-paper.tex",
        "docs/investigations/operations-paper.tex.bak",
        "docs/investigations/operations-paper.TeX",
        "docs/Investigations/operations-paper.tex",
        "docs/investigations/-paper.tex",
        "skills/team/SKILL.md",
        "deploy/skills/operations-paper.tex",
        "deploy/worker/README.md",
        "README.md",
    ],
)
def test_actual_guard_still_rejects_identity_in_ordinary_tracked_files(
    tmp_path, monkeypatch, ordinary
):
    tracked_repo(
        tmp_path,
        monkeypatch,
        {
            "docs/investigations/new-result-paper.tex": "Paper BODY names Natasha.\n",
            ordinary: "The agent_natasha worker started.\n",
        },
    )
    with pytest.raises(AssertionError, match="operator/per-fleet identity leaked") as error:
        guard.test_docs_carry_no_operator_identity()
    assert ordinary in str(error.value)
