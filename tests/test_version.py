import tomllib
from pathlib import Path

import pytest

import meeting_blackout

PYPROJECT = Path(__file__).parents[1] / "pyproject.toml"


@pytest.mark.skipif(not PYPROJECT.exists(), reason="not running from a source checkout")
def test_versions_match():
    pyproject = tomllib.loads(PYPROJECT.read_text())
    assert pyproject["project"]["version"] == meeting_blackout.__version__
