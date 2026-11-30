from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
BIBLIOGRAPHY = (
    ROOT / "docs" / "investigations" / "related-work-memory-bibliography.md"
)


def test_bibliography_is_a_complete_related_work_soul_node() -> None:
    text = BIBLIOGRAPHY.read_text()

    assert "**Soul tags:** `[paper, related-work, research]`" in text
    assert "arXiv `cs.AI` and `cs.MA`, 2024-2026" in text
    assert len(re.findall(r"^### \d+\.", text, flags=re.MULTILINE)) == 12
    assert len(re.findall(r"^\*\*Relevance:\*\*", text, flags=re.MULTILINE)) == 12


def test_bibliography_covers_each_requested_research_axis() -> None:
    text = BIBLIOGRAPHY.read_text().lower()

    for phrase in (
        "multi-agent epistemic networks and knowledge propagation",
        "persistent memory and retrieval dynamics",
        "splay-tree memory in ai systems: result and research gap",
        "cross-agent",
        "warm-start bias",
    ):
        assert phrase in text

    assert "no 2024-2026 `cs.ai` or `cs.ma` paper" in text
