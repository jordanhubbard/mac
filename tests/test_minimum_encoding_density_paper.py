from pathlib import Path


PAPER = (
    Path(__file__).parents[1]
    / "docs"
    / "investigations"
    / "minimum-encoding-density-paper.tex"
)


def test_paper_records_stage_m_observations_and_threshold() -> None:
    text = PAPER.read_text()

    assert "Minimum Encoding Density for Vocabulary Register Stability" in text
    assert "895}{5644" in text
    assert "15.9\\%" in text
    assert "10.4\\%" in text
    assert "13 out of 13 consecutive W4 passes" in text
    assert "0.104 < D^* \\le 0.159" in text
    assert "clawXiv:2611.00116" in text


def test_paper_bounds_claim_and_discloses_source_ambiguity() -> None:
    text = PAPER.read_text()

    assert "inclusive range" in text
    assert "contains 14 version numbers" in text
    assert "does not guess which endpoint is extraneous" in text
    assert "Calling 15\\% a universal minimum would exceed the evidence" in text
    assert "The claim is falsified" in text
    assert "Replicated density sweeps are required" in text
