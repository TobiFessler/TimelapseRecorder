"""Recording controls: start, stop and retime the live scene (step 5.5)."""

import contextlib
import json

import pytest
from fastapi.testclient import TestClient

from zeitmaschine.config import Config
from zeitmaschine.scenes import (
    SCENE_FILE,
    SCENES_DIR,
    SceneMeta,
    create_frames_file,
    read_scene_meta,
    write_data_version,
    write_scene_meta,
)
from zeitmaschine.web.app import create_app
from zeitmaschine.web.system import FakeSystem

NO_RECORDING = "Es läuft keine Aufnahme."
MESSAGES = {
    "title": "Der Titel muss 1 bis 80 Zeichen lang sein.",
    "interval_s": "Das Intervall muss zwischen 1 s und 24 h liegen.",
}


@contextlib.contextmanager
def web(data_dir):
    """A running app over data_dir whose poller never ticks by itself.

    So a status that changes after a request was published by the request.
    """
    write_data_version(data_dir)
    app = create_app(
        Config(data_dir),
        FakeSystem(),
        static_dir=data_dir / "no-static",
        status_period_s=3600.0,
    )
    with TestClient(app) as client:
        yield client


def make_scene(data_dir, slug, *, live, interval_s=30.0):
    """A scene titled after its slug, without frames."""
    scene_dir = data_dir / SCENES_DIR / slug
    scene_dir.mkdir(parents=True)
    write_scene_meta(scene_dir, SceneMeta(slug.title(), live, interval_s))
    create_frames_file(scene_dir)


def meta(data_dir, slug):
    """The scene's scene.toml as it is on disk now."""
    return read_scene_meta(data_dir / SCENES_DIR / slug / SCENE_FILE)


def scene_ids(data_dir):
    """The scene folders, sorted."""
    folder = data_dir / SCENES_DIR
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def test_start_records_a_new_live_scene_with_the_trimmed_title(tmp_path):
    with web(tmp_path) as client:
        response = client.post(
            "/api/recording", json={"title": "  Garten  ", "interval_s": 10}
        )
        recorder = client.get("/api/status").json()["recorder"]

    assert response.status_code == 200
    scene_id = response.json()["id"]
    assert meta(tmp_path, scene_id) == SceneMeta("Garten", True, 10.0)
    assert recorder["live_scene_id"] == scene_id
    assert recorder["live_scene_title"] == "Garten"


def test_l1_start_ends_the_running_scene(tmp_path):
    make_scene(tmp_path, "alt", live=True)

    with web(tmp_path) as client:
        response = client.post(
            "/api/recording", json={"title": "Neu", "interval_s": 60}
        )
        recorder = client.get("/api/status").json()["recorder"]

    assert not meta(tmp_path, "alt").live
    assert meta(tmp_path, response.json()["id"]).live
    assert recorder["live_scene_title"] == "Neu"


def test_stop_ends_the_live_scene(tmp_path):
    make_scene(tmp_path, "garten", live=True)

    with web(tmp_path) as client:
        response = client.post("/api/recording/stop")
        recorder = client.get("/api/status").json()["recorder"]

    assert response.json() == {"id": "garten"}
    assert not meta(tmp_path, "garten").live
    assert recorder["live_scene_id"] is None


def test_retime_changes_the_live_scenes_interval(tmp_path):
    make_scene(tmp_path, "garten", live=True, interval_s=30.0)

    with web(tmp_path) as client:
        response = client.patch("/api/recording", json={"interval_s": 300})
        recorder = client.get("/api/status").json()["recorder"]

    assert response.json() == {"id": "garten"}
    assert meta(tmp_path, "garten").interval_s == 300.0
    assert recorder["interval_s"] == 300.0


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("POST", "/api/recording/stop", None),
        ("PATCH", "/api/recording", {"interval_s": 60}),
    ],
)
def test_stop_and_retime_without_live_scene_are_409(
    tmp_path, method, path, body
):
    make_scene(tmp_path, "gestoppt", live=False)

    with web(tmp_path) as client:
        response = client.request(method, path, json=body)

    assert response.status_code == 409
    assert response.json() == {"detail": NO_RECORDING}
    assert meta(tmp_path, "gestoppt") == SceneMeta("Gestoppt", False, 30.0)


def start_body(title='"a"', interval="30"):
    """A raw start request body, so it can hold what JSON cannot."""
    return f'{{"title": {title}, "interval_s": {interval}}}'


@pytest.mark.parametrize(
    "method, body, field",
    [
        ("POST", start_body(title='""'), "title"),
        ("POST", start_body(title='" \\n "'), "title"),
        ("POST", start_body(title=json.dumps("x" * 81)), "title"),
        ("POST", start_body(interval="0"), "interval_s"),
        ("POST", start_body(interval="0.5"), "interval_s"),
        ("POST", start_body(interval="86401"), "interval_s"),
        ("POST", start_body(interval="NaN"), "interval_s"),
        ("POST", start_body(interval="1e400"), "interval_s"),
        ("POST", start_body(interval="1" + "0" * 400), "interval_s"),
        ("POST", start_body(interval='"zehn"'), "interval_s"),
        ("PATCH", '{"interval_s": 0}', "interval_s"),
        ("PATCH", '{"interval_s": 86401}', "interval_s"),
    ],
)
def test_invalid_input_is_refused_at_its_field_in_german(
    tmp_path, method, body, field
):
    make_scene(tmp_path, "garten", live=True)

    with web(tmp_path) as client:
        response = client.request(
            method,
            "/api/recording",
            content=body,
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 422
    [error] = response.json()["detail"]
    assert (error["loc"], error["msg"]) == (["body", field], MESSAGES[field])
    assert scene_ids(tmp_path) == ["garten"]
    assert meta(tmp_path, "garten") == SceneMeta("Garten", True, 30.0)
