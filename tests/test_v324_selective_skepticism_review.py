import subprocess
from pathlib import Path


def test_v324_selective_skepticism_review_verifies() -> None:
    root = Path(__file__).parents[1]
    result = subprocess.run(
        [str(root / "tools/v324-selective-skepticism-review/verify_review.py")],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.startswith("PASS:")
