import os
import tempfile

# Must be set before meeting_blackout.config is imported (paths are computed at import).
_tmp = tempfile.mkdtemp(prefix="meeting-blackout-test-")
os.environ["XDG_CONFIG_HOME"] = os.path.join(_tmp, "config")
os.environ["XDG_STATE_HOME"] = os.path.join(_tmp, "state")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


@pytest.fixture(autouse=True)
def clean_state():
    from meeting_blackout.config import STATE_FILE

    STATE_FILE.unlink(missing_ok=True)
    yield
