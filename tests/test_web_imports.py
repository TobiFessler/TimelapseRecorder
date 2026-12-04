"""The web service never loads the recorder (OpenCV) or the player (pygame)."""

import json
import subprocess
import sys

# The command line and every module of the web package imported, the config
# read as the web command reads it (with a [keys] table, whose check needs
# pygame), the app started and a recording started through it, in a fresh
# interpreter, so no other test's import hides one.
_WEB_RUN = r"""
import importlib
import json
import pkgutil
import sys
from pathlib import Path

from fastapi.testclient import TestClient

import zeitmaschine.__main__
import zeitmaschine.web
from zeitmaschine.config import load_config
from zeitmaschine.scenes import write_data_version
from zeitmaschine.web.app import create_app
from zeitmaschine.web.system import FakeSystem

for module in pkgutil.iter_modules(zeitmaschine.web.__path__):
    importlib.import_module(f"zeitmaschine.web.{module.name}")
data_dir = Path(sys.argv[1])
write_data_version(data_dir)
(data_dir / "config.toml").write_text('[keys]\nplay = "space"\n')
app = create_app(
    load_config(data_dir, check_keys=False),
    FakeSystem(),
    static_dir=data_dir / "no-static",
    status_period_s=3600.0,
)
with TestClient(
    app, base_url="http://localhost", headers={"X-Zeitmaschine": "1"}
) as client:
    started = client.post(
        "/api/recording", json={"title": "Garten", "interval_s": 30}
    ).status_code
print(json.dumps({
    "started": started,
    "recorder": "zeitmaschine.recorder" in sys.modules,
    "cv2": "cv2" in sys.modules,
    "pygame": "pygame" in sys.modules,
}))
"""


def test_web_never_loads_the_recorder_cv2_or_pygame(tmp_path):
    # The web process shares the Pi with player and recorder: OpenCV and
    # pygame would only cost it memory (decision 13: only the recorder opens
    # the camera; only the player draws).
    result = subprocess.run(
        [sys.executable, "-c", _WEB_RUN, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )

    outcome = json.loads(result.stdout.splitlines()[-1])
    assert outcome == {
        "started": 200,
        "recorder": False,
        "cv2": False,
        "pygame": False,
    }
