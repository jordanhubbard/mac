"""Release version metadata contract."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_release_version_is_single_sourced():
    """Package metadata derives the version from the Python source."""
    assert "__version__" in (ROOT / "src" / "mac" / "__init__.py").read_text(encoding="utf-8")
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'dynamic = ["version"]' in pyproject, (
        "pyproject must derive the version dynamically; multiple version authorities disagree"
    )
