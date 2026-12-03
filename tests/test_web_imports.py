"""The web service never loads the recorder, and so never OpenCV."""

import json
import subprocess
import sys

# Every module of the web package imported, the app started and a
# recording started through it, in a fresh interpreter, so no other test's
# import hides one.
_WEB_RUN = r"""
import importlib
import json
import pkgutil
import sys
from pathlib import Path

from fastapi.testclient import TestClient

import zeitmaschine.web
from zeitmaschine.config import Config
from zeitmaschine.scenes import write_data_version
from zeitmaschine.web.app import create_app
from zeitmaschine.web.system import FakeSystem

for module in pkgutil.iter_modules(zeitmaschine.web.__path__):
    importlib.import_module(f"zeitmaschine.web.{module.name}")
data_dir = Path(sys.argv[1])
write_data_version(data_dir)
app = create_app(
    Config(data_dir),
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
}))
"""


def test_web_never_loads_the_recorder_or_cv2(tmp_path):
    # The web process shares the Pi with player and recorder: OpenCV would
    # only cost it memory (decision 13: only the recorder opens the camera).
    result = subprocess.run(
        [sys.executable, "-c", _WEB_RUN, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )

    outcome = json.loads(result.stdout.splitlines()[-1])
    assert outcome == {"started": 200, "recorder": False, "cv2": False}
