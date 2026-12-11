import runpy
from pathlib import Path


def test_review_verifier():
    runpy.run_path(
        str(Path(__file__).parents[1] / "tools/v324-corrective-wit-v2-review/verify_review.py"),
        run_name="__main__",
    )
