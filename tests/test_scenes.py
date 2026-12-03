"""Scene format and catalog (step 2.1): S10, L1, L7, O6.

Hidden scenes and scene.toml updates (step 5.1): S11.
"""

import logging
import os
import threading
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from zeitmaschine import recorder, scenes
from zeitmaschine.camera import FakeCamera
from zeitmaschine.director import FrameTime
from zeitmaschine.recorder import Machine, Recorder
from zeitmaschine.scenes import (
    FRAMES_FILE,
    META_LOCK,
    SCENE_FILE,
    SCENES_DIR,
    VERSION_FILE,
    Catalog,
    Crop,
    FrameEntry,
    SceneMeta,
    append_frame,
    create_frames_file,
    live_scenes,
    load_scene,
    lock_file,
    new_scene,
    next_index,
    read_scene_meta,
    retime_live,
    set_scene_order,
    stop_live,
    update_scene_meta,
    write_data_version,
    write_scene_meta,
)

CET = timezone(timedelta(hours=1))
START = datetime(2026, 7, 1, 12, 0, tzinfo=CET)
META = SceneMeta(title="Szene", live=False, interval_s=10.0)


def entry(index, elapsed=None, wall=None, confirmed=False, gap=False):
    """A frame line for <index:06d>.jpg."""
    return FrameEntry(index, f"{index:06d}.jpg", elapsed, wall, confirmed, gap)


def timed(index, start=START, interval=10.0):
    """A frame with elapsed and a confirmed wall time."""
    elapsed = index * interval
    wall = start + timedelta(seconds=elapsed)
    return entry(index, elapsed, wall, confirmed=True)


def make_scene(data_dir, slug, meta=META, frames=(), jpegs=True):
    """A scene folder written with the format writers."""
    scene_dir = data_dir / SCENES_DIR / slug
    scene_dir.mkdir(parents=True)
    write_scene_meta(scene_dir, meta)
    create_frames_file(scene_dir)
    for frame in frames:
        add_frame(scene_dir, frame, jpeg=jpegs)
    return scene_dir


def add_frame(scene_dir, frame, jpeg=True):
    """In the recorder's order: the JPEG first, then its line."""
    if jpeg:
        (scene_dir / frame.file).write_bytes(b"jpeg")
    append_frame(scene_dir, frame)


def append_raw(scene_dir, data):
    """Bytes appended to frames.csv as they are, e.g. a partial line."""
    with (scene_dir / FRAMES_FILE).open("ab") as file:
        file.write(data)


def ids(catalog):
    """Scene ids in display order."""
    return [info.id for info in catalog.scenes()]


@pytest.fixture(name="data_dir")
def fixture_data_dir(tmp_path):
    """An empty data folder with VERSION and scenes/."""
    write_data_version(tmp_path)
    (tmp_path / SCENES_DIR).mkdir()
    return tmp_path


# --- Format round-trip ------------------------------------------------------


@pytest.mark.parametrize(
    "meta",
    [
        SceneMeta(title="Plain", live=False, interval_s=5.0),
        SceneMeta(
            title='Grüße "aus" C:\\Bühne\\ – ok',
            live=True,
            interval_s=0.5,
            description="Zeile 1\nZeile 2\tmit Tab \x7f und \x00",
            order=-3,
            crop=Crop(left=0, top=15, right=0, bottom=0),
            start_wall=START,
            hidden=True,
        ),
        SceneMeta(
            title="Naive start",
            live=False,
            interval_s=300.0,
            start_wall=datetime(2026, 7, 1, 12, 0, 30, 250000),
        ),
    ],
)
def test_scene_toml_round_trips_through_tomllib(tmp_path, meta):
    write_scene_meta(tmp_path, meta)
    assert read_scene_meta(tmp_path / SCENE_FILE) == meta


def test_frames_csv_round_trips(data_dir):
    frames = [
        entry(0, 0.0, START, confirmed=True),
        entry(1, 10.25, START + timedelta(seconds=10.25)),
        entry(2, 3600.125, None, gap=True),
        entry(3),
        FrameEntry(4, "frame, with comma.jpg", 1e-3, None, False, False),
    ]
    scene_dir = make_scene(data_dir, "a", frames=frames)
    assert load_scene(scene_dir).frames == frames


def test_newer_format_with_extra_keys_and_columns_stays_readable(data_dir):
    scene_dir = data_dir / SCENES_DIR / "a"
    scene_dir.mkdir()
    (scene_dir / SCENE_FILE).write_text(
        'title = "A"\nlive = false\ninterval_s = 5\nfuture = [1, 2]\n'
    )
    (scene_dir / FRAMES_FILE).write_text(
        "extra,index,file,elapsed_s,wall,wall_confirmed,gap_before\n"
        "x,0,000000.jpg,0.0,,0,0\n"
    )
    (scene_dir / "000000.jpg").write_bytes(b"jpeg")
    scene = load_scene(scene_dir)
    assert scene.meta == SceneMeta("A", live=False, interval_s=5.0)
    assert scene.frames == [entry(0, 0.0)]


@pytest.mark.parametrize(
    "toml",
    [
        'start_wall = "2026-07-01T12:00:00+01:00"',
        "start_wall = 2026-07-01T12:00:00+01:00",
    ],
    ids=["string", "toml datetime"],
)
def test_start_wall_is_an_iso_string_or_a_toml_datetime(tmp_path, toml):
    (tmp_path / SCENE_FILE).write_text(
        f'title = "A"\nlive = false\ninterval_s = 5\n{toml}\n'
    )
    assert read_scene_meta(tmp_path / SCENE_FILE).start_wall == START


@pytest.mark.parametrize(
    "toml, key",
    [
        ("description = 1", "description"),
        ('order = "1"', "order"),
        ("crop = { left = -1 }", "crop"),
        ('crop = { top = "15" }', "crop"),
        ('start_wall = "gestern"', "start_wall"),
        ("start_wall = 2026-07-01", "start_wall"),
        ("start_wall = 0001-01-01T00:00:00", "start_wall"),
        ('hidden = "ja"', "hidden"),
    ],
)
def test_bad_optional_key_is_ignored_with_a_warning(
    tmp_path, caplog, toml, key
):
    (tmp_path / SCENE_FILE).write_text(
        f'title = "A"\nlive = false\ninterval_s = 5\n{toml}\n'
    )
    with caplog.at_level(logging.WARNING):
        meta = read_scene_meta(tmp_path / SCENE_FILE)
    assert meta == SceneMeta("A", live=False, interval_s=5.0)
    assert [m for m in caplog.messages if f"{key} ignored" in m]


# --- Writers ----------------------------------------------------------------


def test_frames_file_appears_only_with_its_whole_header(tmp_path, monkeypatch):
    def power_cut(_fd):
        raise OSError("power cut")

    monkeypatch.setattr(os, "fsync", power_cut)
    with pytest.raises(OSError):
        create_frames_file(tmp_path)
    assert not (tmp_path / FRAMES_FILE).exists()


def test_frames_file_is_never_created_over_an_existing_one(data_dir):
    scene_dir = make_scene(data_dir, "a", frames=[timed(0)])
    before = (scene_dir / FRAMES_FILE).read_bytes()
    with pytest.raises(FileExistsError):
        create_frames_file(scene_dir)
    assert (scene_dir / FRAMES_FILE).read_bytes() == before


def test_append_to_an_empty_frames_file_writes_the_header_first(data_dir):
    scene_dir = make_scene(data_dir, "a")
    (scene_dir / FRAMES_FILE).write_bytes(b"")
    add_frame(scene_dir, timed(0))
    add_frame(scene_dir, timed(1))
    assert load_scene(scene_dir).frames == [timed(0), timed(1)]


@pytest.mark.parametrize("name", ["", "../a.jpg", "sub/a.jpg", "a\nb.jpg"])
def test_append_rejects_a_file_name_the_reader_would_refuse(data_dir, name):
    scene_dir = make_scene(data_dir, "a")
    with pytest.raises(ValueError):
        append_frame(scene_dir, FrameEntry(0, name, None, None, False, False))


def cut_last_newline(scene_dir):
    """A power cut just before the newline of the last line."""
    path = scene_dir / FRAMES_FILE
    path.write_bytes(path.read_bytes()[:-1])


@pytest.mark.parametrize(
    "damage, expected",
    [
        pytest.param(lambda d: None, 2, id="intact"),
        pytest.param(cut_last_newline, 2, id="last line without newline"),
        pytest.param(
            lambda d: (d / "000007.jpg").write_bytes(b"jpeg"),
            8,
            id="jpeg without line",
        ),
        pytest.param(
            lambda d: append_raw(d, b"9" * 400 + b",x.jpg,,,0,0\n"),
            2,
            id="corrupt line index",
        ),
        pytest.param(
            lambda d: (d / "1000000000.jpg").write_bytes(b"jpeg"),
            2,
            id="corrupt jpeg index",
        ),
    ],
)
def test_next_index_is_above_every_index_on_disk(data_dir, damage, expected):
    scene_dir = make_scene(data_dir, "a", frames=[timed(0), timed(1)])
    damage(scene_dir)
    assert next_index(scene_dir) == expected


def test_next_index_of_a_new_scene_is_zero(data_dir):
    assert next_index(make_scene(data_dir, "a")) == 0


# --- Tolerance --------------------------------------------------------------


def test_truncated_last_line_is_ignored(data_dir):
    scene_dir = make_scene(data_dir, "a", frames=[timed(0), timed(1)])
    (scene_dir / "000002.jpg").write_bytes(b"jpeg")
    append_raw(scene_dir, b"2,000002.jpg,20.0,2026-07-01T12:0")
    assert load_scene(scene_dir).frames == [timed(0), timed(1)]


def test_malformed_line_is_skipped_with_a_log_line(data_dir, caplog):
    scene_dir = make_scene(data_dir, "a", frames=[timed(0)])
    append_raw(scene_dir, b"1,000001.jpg,not a number,,0,0\n")
    add_frame(scene_dir, timed(2))
    with caplog.at_level(logging.WARNING):
        frames = load_scene(scene_dir).frames
    assert frames == [timed(0), timed(2)]
    assert len(caplog.messages) == 1
    assert caplog.messages[0].startswith("a: line 3 of frames.csv skipped")


def test_append_after_a_truncated_line_keeps_the_new_frame(data_dir):
    scene_dir = make_scene(data_dir, "a", frames=[timed(0)])
    append_raw(scene_dir, b"1,000001.jp")
    add_frame(scene_dir, timed(2))
    assert load_scene(scene_dir).frames == [timed(0), timed(2)]


@pytest.mark.parametrize(
    "wall", [datetime(1, 1, 1), datetime(9999, 12, 31, 23, 59, 59)]
)
def test_line_with_a_wall_time_out_of_range_is_skipped(data_dir, caplog, wall):
    scene_dir = make_scene(data_dir, "a", frames=[timed(0)])
    add_frame(scene_dir, entry(1, 10.0, wall))
    add_frame(scene_dir, timed(2))
    with caplog.at_level(logging.WARNING):
        infos = Catalog(data_dir).scenes()
    assert [(i.id, i.frame_count) for i in infos] == [("a", 2)]
    assert [m for m in caplog.messages if "line 3 of frames.csv skipped" in m]


def test_lines_without_their_jpeg_are_dropped_with_a_log_line(data_dir, caplog):
    scene_dir = make_scene(data_dir, "a", frames=[timed(0)])
    add_frame(scene_dir, timed(1), jpeg=False)
    add_frame(scene_dir, timed(2), jpeg=False)
    with caplog.at_level(logging.WARNING):
        frames = load_scene(scene_dir).frames
    assert frames == [timed(0)]
    assert caplog.messages == ["a: 2 frame lines without their JPEG dropped"]


def test_file_names_outside_the_scene_folder_are_rejected(data_dir):
    scene_dir = make_scene(data_dir, "a", frames=[timed(0)])
    (data_dir / SCENES_DIR / "outside.jpg").write_bytes(b"jpeg")
    append_raw(scene_dir, b"1,../outside.jpg,10.0,,0,0\n")
    assert load_scene(scene_dir).frames == [timed(0)]


# --- reload_if_changed ------------------------------------------------------


def test_reload_if_changed_reads_only_appended_lines(data_dir):
    scene_dir = make_scene(data_dir, "a", frames=[timed(0), timed(1)])
    scene = load_scene(scene_dir)
    loaded = list(scene.frames)
    add_frame(scene_dir, timed(2))
    add_frame(scene_dir, timed(3))
    assert scene.reload_if_changed()
    assert scene.frames == [timed(0), timed(1), timed(2), timed(3)]
    # The frames read before are kept, not parsed again.
    assert all(a is b for a, b in zip(scene.frames, loaded))


def test_reload_if_changed_without_change_returns_false(data_dir):
    scene = load_scene(make_scene(data_dir, "a", frames=[timed(0)]))
    assert not scene.reload_if_changed()


def test_reload_takes_a_partial_line_once_it_is_complete(data_dir):
    scene_dir = make_scene(data_dir, "a", frames=[timed(0)])
    scene = load_scene(scene_dir)
    (scene_dir / "000001.jpg").write_bytes(b"jpeg")
    append_raw(scene_dir, b"1,000001.jpg,10.0,")
    assert not scene.reload_if_changed()
    append_raw(scene_dir, b",0,0\n")
    assert scene.reload_if_changed()
    assert scene.frames == [timed(0), entry(1, 10.0)]


def replace_frames_file(scene_dir):
    """A new frames.csv holding only frame 1."""
    (scene_dir / FRAMES_FILE).unlink()
    create_frames_file(scene_dir)
    append_frame(scene_dir, timed(1))


def test_reload_reads_a_replaced_file_in_full(data_dir):
    scene_dir = make_scene(data_dir, "a", frames=[timed(0), timed(1)])
    scene = load_scene(scene_dir)
    replace_frames_file(scene_dir)
    assert scene.reload_if_changed()
    assert scene.frames == [timed(1)]


def test_reload_reads_a_file_rewritten_in_place_in_full(data_dir):
    scene_dir = make_scene(data_dir, "a", frames=[timed(0), timed(1)])
    scene = load_scene(scene_dir)
    other = make_scene(data_dir, "b", frames=[timed(5), timed(6), timed(7)])
    for name in ("000005.jpg", "000006.jpg", "000007.jpg"):
        (scene_dir / name).write_bytes(b"jpeg")
    inode = (scene_dir / FRAMES_FILE).stat().st_ino
    # Truncate and write: the inode stays, the file only grows.
    (scene_dir / FRAMES_FILE).write_bytes((other / FRAMES_FILE).read_bytes())
    assert (scene_dir / FRAMES_FILE).stat().st_ino == inode
    assert scene.reload_if_changed()
    assert scene.frames == [timed(5), timed(6), timed(7)]


@pytest.mark.parametrize(
    "change, generations",
    [
        pytest.param(lambda d: add_frame(d, timed(2)), 0, id="append"),
        pytest.param(replace_frames_file, 1, id="replace"),
    ],
)
def test_generation_grows_only_when_frames_are_read_in_full(
    data_dir, change, generations
):
    scene_dir = make_scene(data_dir, "a", frames=[timed(0), timed(1)])
    scene = load_scene(scene_dir)
    before = scene.generation
    change(scene_dir)
    assert scene.reload_if_changed()
    assert scene.generation - before == generations


def test_reload_picks_up_a_changed_scene_toml(data_dir):
    scene_dir = make_scene(data_dir, "a", frames=[timed(0)])
    scene = load_scene(scene_dir)
    write_scene_meta(scene_dir, SceneMeta("Neu", live=True, interval_s=2.0))
    assert scene.reload_if_changed()
    assert scene.meta.title == "Neu"


# --- Catalog ----------------------------------------------------------------


def test_l1_live_first_then_order_then_start_time_then_slug(data_dir):
    later = START + timedelta(days=1)
    make_scene(data_dir, "a-nothing", frames=[entry(0)])
    make_scene(data_dir, "b-nothing", frames=[entry(0)])
    make_scene(data_dir, "c-first-wall", frames=[timed(0, start=later)])
    make_scene(
        data_dir,
        "d-start-wall",
        SceneMeta("d", live=False, interval_s=1.0, start_wall=START),
        frames=[entry(0)],
    )
    make_scene(
        data_dir,
        "e-order-2",
        SceneMeta("e", live=False, interval_s=1.0, order=2),
        frames=[entry(0)],
    )
    make_scene(
        data_dir,
        "f-order-1",
        SceneMeta("f", live=False, interval_s=1.0, order=1),
        frames=[entry(0)],
    )
    make_scene(
        data_dir,
        "g-live",
        SceneMeta("g", live=True, interval_s=1.0, order=9),
        frames=[entry(0)],
    )
    assert ids(Catalog(data_dir)) == [
        "g-live",
        "f-order-1",
        "e-order-2",
        "d-start-wall",
        "c-first-wall",
        "a-nothing",
        "b-nothing",
    ]


def test_l1_of_several_live_scenes_the_one_written_last_stays_live(
    data_dir, caplog
):
    live = SceneMeta("Live", live=True, interval_s=10.0)
    # The slug alone would pick "alt", the frames.csv written last "neu".
    alt = make_scene(data_dir, "alt", live, frames=[timed(0)])
    make_scene(data_dir, "neu", live, frames=[timed(0)])
    os.utime(alt / FRAMES_FILE, (1, 1))
    with caplog.at_level(logging.WARNING):
        infos = Catalog(data_dir).scenes()
    assert [(i.id, i.is_live) for i in infos] == [
        ("neu", True),
        ("alt", False),
    ]
    assert caplog.messages == ["several live scenes: neu stays live, not alt"]


@pytest.mark.parametrize(
    "break_scene, reason",
    [
        pytest.param(
            lambda d: (d / SCENE_FILE).unlink(),
            "scene.toml missing",
            id="no scene.toml",
        ),
        pytest.param(
            lambda d: (d / SCENE_FILE).write_text("title = "),
            "scene.toml: ",
            id="broken scene.toml",
        ),
        pytest.param(
            lambda d: (d / SCENE_FILE).write_text(
                "title = 1\nlive = false\ninterval_s = 1.0\n"
            ),
            "title: unexpected value 1",
            id="wrong type",
        ),
        pytest.param(
            lambda d: (d / SCENE_FILE).write_text(
                f'title = "x"\nlive = false\ninterval_s = {"9" * 400}\n'
            ),
            "int too large to convert to float",
            id="interval_s overflows",
        ),
        pytest.param(
            lambda d: (d / FRAMES_FILE).write_text("index,file\n"),
            "header lacks",
            id="bad header",
        ),
        pytest.param(lambda d: None, "no readable frames", id="no frames"),
        pytest.param(
            lambda d: append_frame(d, timed(0)),
            "no readable frames",
            id="no jpegs",
        ),
    ],
)
def test_s10_unloadable_scene_is_skipped_with_a_log_line(
    data_dir, caplog, break_scene, reason
):
    make_scene(data_dir, "good", frames=[timed(0)])
    break_scene(make_scene(data_dir, "broken"))
    with caplog.at_level(logging.WARNING):
        catalog = Catalog(data_dir)
    assert ids(catalog) == ["good"]
    assert any(
        m.startswith("scene broken skipped") and reason in m
        for m in caplog.messages
    ), caplog.messages


def test_s10_skipped_scene_is_logged_once_across_refreshes(data_dir, caplog):
    make_scene(data_dir, "empty")
    with caplog.at_level(logging.WARNING):
        catalog = Catalog(data_dir)
        catalog.refresh()
    assert caplog.messages == ["scene empty skipped: no readable frames"]


def test_dot_folders_are_not_scenes(data_dir):
    make_scene(data_dir, "a", frames=[timed(0)])
    make_scene(data_dir, ".trash", frames=[timed(0)])
    assert ids(Catalog(data_dir)) == ["a"]


def test_scenes_stay_when_the_scenes_folder_cannot_be_listed(data_dir, caplog):
    make_scene(data_dir, "a", frames=[timed(0)])
    catalog = Catalog(data_dir)
    (data_dir / SCENES_DIR).rename(data_dir / "moved")
    with caplog.at_level(logging.WARNING):
        catalog.refresh()
    assert ids(catalog) == ["a"]
    assert [m for m in caplog.messages if m.startswith("scenes not listed")]


def test_l7_live_scene_without_frames_is_listed_with_zero_frames(data_dir):
    make_scene(data_dir, "live", SceneMeta("Live", live=True, interval_s=5.0))
    infos = Catalog(data_dir).scenes()
    assert [(i.id, i.is_live, i.frame_count) for i in infos] == [
        ("live", True, 0)
    ]


def test_refresh_picks_up_added_removed_and_grown_scenes(data_dir):
    make_scene(data_dir, "gone", frames=[timed(0)])
    grows = make_scene(data_dir, "grows")
    catalog = Catalog(data_dir)
    assert ids(catalog) == ["gone"]
    for path in (data_dir / SCENES_DIR / "gone").iterdir():
        path.unlink()
    (data_dir / SCENES_DIR / "gone").rmdir()
    add_frame(grows, timed(0))
    make_scene(data_dir, "new", frames=[timed(0)])
    catalog.refresh()
    assert ids(catalog) == ["grows", "new"]


def test_scene_info_maps_the_loaded_frames(data_dir):
    make_scene(
        data_dir,
        "a",
        SceneMeta("Titel", live=False, interval_s=10.0, description="Text"),
        frames=[timed(0), timed(1), timed(6)],
    )
    make_scene(data_dir, "b", frames=[entry(0), entry(1)])
    a, b = Catalog(data_dir).scenes()
    assert (a.title, a.description, a.frame_count) == ("Titel", "Text", 3)
    assert (a.real_duration_s, b.real_duration_s) == (60.0, None)
    assert not a.live_fresh


def test_o6_frame_time_carries_what_the_frame_line_knows(data_dir):
    frames = [
        entry(0, 0.0, START, confirmed=True),
        entry(1, 10.0, START + timedelta(seconds=10)),
        entry(2, None, START + timedelta(seconds=20)),
    ]
    make_scene(data_dir, "a", frames=frames)
    catalog = Catalog(data_dir)
    assert [catalog.frame_time("a", i) for i in range(4)] == [
        FrameTime(0.0, START, True),
        FrameTime(10.0, START + timedelta(seconds=10), False),
        None,
        None,
    ]
    assert catalog.frame_time("unknown", 0) is None


@pytest.mark.parametrize(
    "version, expected",
    [
        (None, "missing, loading anyway"),
        ("2", "is '2', this player knows 1; loading anyway"),
        ("eins", "is 'eins', this player knows 1; loading anyway"),
    ],
)
def test_unexpected_version_warns_and_loads_anyway(
    data_dir, caplog, version, expected
):
    make_scene(data_dir, "a", frames=[timed(0)])
    if version is None:
        os.remove(data_dir / VERSION_FILE)
    else:
        (data_dir / VERSION_FILE).write_text(version)
    with caplog.at_level(logging.WARNING):
        catalog = Catalog(data_dir)
    assert ids(catalog) == ["a"]
    assert [m for m in caplog.messages if expected in m]


# --- Hidden scenes (S11) ------------------------------------------------------

LIVE = SceneMeta("Live", live=True, interval_s=10.0)


@pytest.mark.parametrize("live", [False, True], ids=["scene", "live scene"])
def test_s11_hidden_scene_is_not_in_the_collection(data_dir, live):
    make_scene(data_dir, "shown", frames=[timed(0)])
    make_scene(
        data_dir,
        "hidden",
        SceneMeta("Hidden", live=live, interval_s=10.0, hidden=True),
        frames=[timed(0)],
    )
    assert ids(Catalog(data_dir)) == ["shown"]


def test_s11_web_catalog_lists_hidden_scenes_and_the_hidden_live_one_first(
    data_dir,
):
    make_scene(data_dir, "shown", frames=[timed(0)])
    make_scene(data_dir, "live", replace(LIVE, hidden=True), frames=[timed(0)])
    infos = Catalog(data_dir, include_hidden=True).scenes()
    assert [(i.id, i.is_live, i.hidden) for i in infos] == [
        ("live", True, True),
        ("shown", False, False),
    ]


def test_s11_hidden_live_scene_is_still_recorded(data_dir):
    make_scene(data_dir, "live", replace(LIVE, hidden=True))
    assert [path.name for path, _ in live_scenes(data_dir)] == ["live"]


def test_s11_scene_hidden_at_runtime_leaves_and_rejoins_the_catalog(data_dir):
    make_scene(data_dir, "shown", frames=[timed(0)])
    scene_dir = make_scene(data_dir, "toggled", frames=[timed(0)])
    catalog = Catalog(data_dir)
    update_scene_meta(scene_dir, hidden=True)
    catalog.refresh()
    assert ids(catalog) == ["shown"]
    update_scene_meta(scene_dir, hidden=False)
    catalog.refresh()
    assert ids(catalog) == ["shown", "toggled"]


def test_s6_title_and_description_changed_from_the_web_reach_the_player(
    data_dir,
):
    scene_dir = make_scene(data_dir, "garten", frames=[timed(0)])
    catalog = Catalog(data_dir)
    update_scene_meta(scene_dir, title="Neuer Titel", description="Neu")
    catalog.refresh()
    [info] = catalog.scenes()
    assert (info.title, info.description) == ("Neuer Titel", "Neu")


def test_visible_scene_toml_has_no_hidden_key(tmp_path):
    write_scene_meta(tmp_path, META)
    assert "hidden" not in (tmp_path / SCENE_FILE).read_text()


# --- scene.toml updates -------------------------------------------------------

ODD_TEXT = 'Grüße "aus" C:\\Bühne\\ \x00\x1f\x7f – ok'


@pytest.mark.parametrize(
    "changes",
    [
        {"title": ODD_TEXT},
        {"description": "Zeile 1\nZeile 2\r\n\t" + ODD_TEXT},
        {"description": None},
        {"order": 3, "hidden": True},
        {"hidden": False},
        {"interval_s": 60},
        {"live": False},
    ],
)
def test_update_scene_meta_round_trips(data_dir, changes):
    old = replace(LIVE, description="Alt", order=1, hidden=True)
    scene_dir = make_scene(data_dir, "a", old)
    written = update_scene_meta(scene_dir, **changes)
    assert written == replace(old, **changes)
    assert read_scene_meta(scene_dir / SCENE_FILE) == written


@pytest.mark.parametrize(
    "changes",
    [
        {"start_wall": None},
        {"crop": None},
        {"live": True},
        {"title": " \n\t"},
        {"title": None},
        {"title": "\ud800"},
        {"order": True},
        {"hidden": 1},
        {"interval_s": 0.5},
        {"interval_s": 86401},
        {"interval_s": float("nan")},
        {"interval_s": 10**400},
    ],
)
def test_update_scene_meta_refuses_what_it_must_not_write(data_dir, changes):
    scene_dir = make_scene(data_dir, "a", LIVE)
    before = (scene_dir / SCENE_FILE).read_bytes()
    with pytest.raises(ValueError):
        update_scene_meta(scene_dir, **changes)
    assert (scene_dir / SCENE_FILE).read_bytes() == before


class ConfirmedMachine(Machine):
    """The real clocks, confirmed by network time, so start_wall is written."""

    def clock_confirmed(self):
        """Always confirmed."""
        return True


@pytest.mark.parametrize("first", ["recorder", "web"])
def test_web_update_and_recorder_start_wall_lose_neither_change(
    data_dir, monkeypatch, first
):
    scene_dir = data_dir / SCENES_DIR / new_scene(data_dir, "Alt")
    rec = Recorder(data_dir, FakeCamera(), machine=ConfirmedMachine())

    def web():
        update_scene_meta(scene_dir, title="Neu")

    # The first writer starts the other one just before it writes.
    module, racer = (
        (recorder, web) if first == "recorder" else (scenes, rec.tick)
    )
    real_write = module.write_scene_meta
    racers = []

    def write_with_racer(path, meta):
        if not racers:
            racers.append(threading.Thread(target=racer))
            racers[0].start()
            # Time enough for the racer to finish, were it not locked out.
            racers[0].join(0.5)
        real_write(path, meta)

    monkeypatch.setattr(module, "write_scene_meta", write_with_racer)
    if first == "recorder":
        rec.tick()
    else:
        web()
    racers[0].join()

    meta = read_scene_meta(scene_dir / SCENE_FILE)
    assert meta.title == "Neu"
    assert meta.start_wall is not None


def test_l1_set_scene_order_numbers_every_scene_hidden_ones_too(data_dir):
    make_scene(data_dir, "a", frames=[timed(0)])
    make_scene(data_dir, "b", replace(META, order=1), frames=[timed(0)])
    make_scene(data_dir, "c", replace(META, hidden=True), frames=[timed(0)])
    set_scene_order(data_dir, ["c", "a", "b"])
    assert ids(Catalog(data_dir, include_hidden=True)) == ["c", "a", "b"]
    assert ids(Catalog(data_dir)) == ["a", "b"]


@pytest.mark.parametrize(
    "order",
    [["a"], ["a", "b", "c"], ["a", "b", "b"], ["a", "x"], []],
    ids=["missing", "unknown", "twice", "unknown instead", "empty"],
)
def test_l1_set_scene_order_refuses_ids_other_than_the_scenes(data_dir, order):
    make_scene(data_dir, "a", frames=[timed(0)])
    make_scene(data_dir, "b", replace(META, hidden=True), frames=[timed(0)])
    with pytest.raises(ValueError):
        set_scene_order(data_dir, order)
    assert ids(Catalog(data_dir, include_hidden=True)) == ["a", "b"]


@pytest.mark.parametrize(
    "live, recording",
    [([], None), (["a"], "a"), (["a", "b", "c"], "b")],
    ids=["none", "one", "several"],
)
def test_l1_stop_live_stops_every_live_scene_and_names_the_recording_one(
    data_dir, live, recording
):
    for slug in ("a", "b", "c", "d"):
        make_scene(
            data_dir, slug, replace(META, live=slug in live), frames=[timed(0)]
        )
    # b's frames.csv changed last, so of several live ones b records.
    for mtime, slug in ((1, "a"), (3, "b"), (2, "c")):
        os.utime(data_dir / SCENES_DIR / slug / FRAMES_FILE, (mtime, mtime))
    assert stop_live(data_dir) == recording
    assert live_scenes(data_dir) == []


@pytest.mark.parametrize(
    "live, retimed", [([], None), (["a"], "a")], ids=["none", "one"]
)
def test_retime_live_changes_only_the_live_scenes_interval(
    data_dir, live, retimed
):
    for slug in ("a", "b"):
        make_scene(
            data_dir, slug, replace(META, live=slug in live), frames=[timed(0)]
        )
    assert retime_live(data_dir, 60.0) == retimed
    assert [
        read_scene_meta(data_dir / SCENES_DIR / slug / SCENE_FILE).interval_s
        for slug in ("a", "b")
    ] == [60.0 if retimed else 10.0, 10.0]


def test_l1_retime_live_retimes_the_scene_live_when_it_gets_the_lock(
    data_dir,
):
    make_scene(data_dir, "alt", replace(META, live=True), frames=[timed(0)])
    retimed = []
    with lock_file(data_dir / META_LOCK):
        thread = threading.Thread(
            target=lambda: retimed.append(retime_live(data_dir, 60.0))
        )
        thread.start()
        thread.join(0.5)
        assert thread.is_alive()  # waiting for the lock
        # A start from another phone meanwhile, as new_scene() does it.
        alt_dir = data_dir / SCENES_DIR / "alt"
        write_scene_meta(alt_dir, META)
        make_scene(data_dir, "neu", replace(META, live=True))
    thread.join()

    assert retimed == ["neu"]
    assert read_scene_meta(alt_dir / SCENE_FILE).interval_s == 10.0
    neu = read_scene_meta(data_dir / SCENES_DIR / "neu" / SCENE_FILE)
    assert neu.interval_s == 60.0
