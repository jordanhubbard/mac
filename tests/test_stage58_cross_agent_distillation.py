from pathlib import Path


PAPER = (
    Path(__file__).resolve().parents[1]
    / "docs"
    / "investigations"
    / "arxiv-paper-v0.md"
)


def test_stage58_cross_agent_distillation_result_is_preserved() -> None:
    text = PAPER.read_text(encoding="utf-8")

    assert "### 7.6 Stages 57-58" in text
    assert "trained on 1,679 session-derived pairs" in text
    assert "v31 fleet-trained LoRA | 4/5 | 0.80" in text
    assert "Qwen3.5-4B-Base, untrained | 0/5 | 0.00" in text
    assert "likely semantic accuracy 5/5" in text
    assert "0.592 bits only to Q8" in text
    assert "stage58_cross_distillation_v31_kev_results.json" in text
