from pathlib import Path


PAPER = (
    Path(__file__).parents[1]
    / "docs"
    / "investigations"
    / "fact-aging-paper.tex"
)


def test_fact_aging_paper_connects_all_three_claims() -> None:
    text = PAPER.read_text()

    assert "\\section{Two-Substrate Architecture}" in text
    assert "\\section{Warmstart Necessity}" in text
    assert "\\section{Fact Aging}" in text
    assert "volatile current state" in text
    assert "previously learned continuity state" in text
    assert "eligible for, not guaranteed to enter" in text


def test_fact_aging_paper_preserves_evidence_status_and_falsifiers() -> None:
    text = PAPER.read_text()

    assert "v116" in text and "v117" in text and "v118" in text
    assert "original v118 result was pending" in text
    assert "v119 and v120 failures" in text
    assert "fact-aging hypothesis is falsified" in text
    assert "Warmstart necessity is falsified" in text
    assert "two-substrate assignment is falsified" in text
