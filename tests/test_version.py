import tomllib
from pathlib import Path

import meeting_blackout


def test_versions_match():
    pyproject = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    assert pyproject["project"]["version"] == meeting_blackout.__version__
