# The one module that knows the format; splitting it would spread that.
# pylint: disable=too-many-lines
"""Scene folders on disk: format, writers, loading and the catalog.

This module is the only place that knows the format; docs/data-format.md
describes it. The catalog loads everything into memory, so the director's
calls in the render loop never touch the disk (S10, L1, L7).
"""

import csv
import errno
import fcntl
import io
import itertools
import json
import logging
import math
import os
import re
import shutil
import time
import tomllib
import unicodedata
import uuid
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple, TextIO

from zeitmaschine.director import FrameTime, SceneInfo
from zeitmaschine.params import Params

logger = logging.getLogger(__name__)

FORMAT_VERSION = 1
VERSION_FILE = "VERSION"
SCENES_DIR = "scenes"
SCENE_FILE = "scene.toml"
FRAMES_FILE = "frames.csv"
FRAME_COLUMNS = (
    "index",
    "file",
    "elapsed_s",
    "wall",
    "wall_confirmed",
    "gap_before",
)
_JPEG_NAME = re.compile(r"([0-9]+)\.jpg")
# Above this an index is corrupt: <index:06d>.jpg would grow without bound.
_MAX_INDEX = 999_999_999
# Written by the recorder, read by the player (docs/data-format.md).
STATUS_FILE = "recorder-status.json"
# Written by the player, read by the web service. Here, not in app.py, so
# the web service need not load the player and pygame for it.
HEARTBEAT_FILE = "player-heartbeat.json"
# Touched by the web service to ask the recorder, the only process that
# opens the camera, for a preview; the recorder answers in PREVIEW_FILE.
PREVIEW_REQUEST_FILE = "preview-request"
PREVIEW_FILE = "preview.jpg"
# The recorder rewrites it at least this often while it runs, unchanged or
# not; an older one is from a recorder that hangs or died (E6).
STATUS_REWRITE_S = 60.0
# Shorter would capture faster than a frame is stored on the Pi's SD card.
MIN_INTERVAL_S = 1.0
MAX_INTERVAL_S = 86400.0  # a day
DEFAULT_INTERVAL_S = 30.0
# Held around every read-modify-write of a scene.toml.
META_LOCK = ".meta.lock"


class SceneError(Exception):
    """A scene folder that cannot be loaded."""


class NotRecording(Exception):
    """The scene a stop names is not the one recording now."""


@dataclass(frozen=True)
class Crop:
    """Insets in pixels cut off each edge of a frame."""

    left: int = 0
    top: int = 0
    right: int = 0
    bottom: int = 0


@dataclass(frozen=True)
class SceneMeta:  # pylint: disable=too-many-instance-attributes
    """The contents of scene.toml.

    start_wall is the confirmed wall time of the recording start; hidden
    takes the scene out of the player's collection (S11); paused stops
    the recorder capturing into the live scene (L10).
    """

    title: str
    live: bool
    interval_s: float
    description: str | None = None
    order: int | None = None
    crop: Crop | None = None
    start_wall: datetime | None = None
    hidden: bool = False
    paused: bool = False


@dataclass(frozen=True)
class FrameEntry:
    """One line of frames.csv.

    elapsed_s counts from the recording start; gap_before marks a frame
    after missing ones: after a restart or over two intervals late (L8).
    """

    index: int
    file: str
    elapsed_s: float | None
    wall: datetime | None
    wall_confirmed: bool
    gap_before: bool


# --- Writers ---------------------------------------------------------------


def write_data_version(data_dir: Path, version: int = FORMAT_VERSION) -> None:
    """Write VERSION, by default the current format version, atomically."""
    _write_atomic(data_dir / VERSION_FILE, f"{version}\n")


def write_scene_meta(scene_dir: Path, meta: SceneMeta) -> None:
    """Write scene.toml atomically into an existing scene folder."""
    _write_atomic(scene_dir / SCENE_FILE, _scene_toml(meta))


def create_frames_file(scene_dir: Path) -> None:
    """Create frames.csv with its header; fails if it already exists.

    The header is made durable in a temp file and then linked into place,
    so a power cut never leaves a frames.csv without its whole header, and
    a link never replaces an existing file. Raises SceneError on a file
    system without hard links, such as FAT or exFAT.
    """
    tmp = _write_temp(scene_dir, _csv_line(FRAME_COLUMNS))
    try:
        os.link(tmp, scene_dir / FRAMES_FILE)
    except OSError as error:
        if error.errno not in (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP):
            raise
        raise SceneError(
            f"{scene_dir}: no hard links; the data folder must be on a POSIX"
            " file system with hard links, such as ext4"
        ) from error
    finally:
        tmp.unlink()
    fsync_dir(scene_dir)


def append_frame(scene_dir: Path, entry: FrameEntry) -> None:
    """Append one line to an existing frames.csv and fsync it."""
    _check_file_name(entry.file)
    line = _csv_line(
        (
            entry.index,
            entry.file,
            "" if entry.elapsed_s is None else repr(entry.elapsed_s),
            "" if entry.wall is None else entry.wall.isoformat(),
            int(entry.wall_confirmed),
            int(entry.gap_before),
        )
    )
    # r+b, not a: appending must never create a file without its header.
    with (scene_dir / FRAMES_FILE).open("r+b") as file:
        if file.seek(0, os.SEEK_END) == 0:
            # Left empty by a power cut while an older version created it.
            line = _csv_line(FRAME_COLUMNS) + line
        else:
            file.seek(-1, os.SEEK_END)
            # A power cut can leave a partial last line. Ending it keeps this
            # line whole; the reader then skips the partial one.
            if file.read(1) != b"\n":
                line = b"\n" + line
        file.write(line)
        file.flush()
        os.fsync(file.fileno())


def next_index(scene_dir: Path) -> int:
    """The index for the next frame: above every index already on disk.

    Counts the lines of frames.csv, a last line without its newline too,
    and every <index>.jpg in the folder. A line or JPEG the reader cannot
    see still holds its index, so a new frame never takes over its file.
    """
    indices = [
        int(match[1])
        for match in map(_JPEG_NAME.fullmatch, os.listdir(scene_dir))
        if match
    ]
    try:
        lines = (scene_dir / FRAMES_FILE).read_bytes().split(b"\n")
    except FileNotFoundError:
        lines = []
    if lines:
        try:
            header = _parse_row(lines[0])
        except (ValueError, csv.Error):
            header = []
        column = header.index("index") if "index" in header else 0
        for raw in lines[1:]:
            try:
                indices.append(int(_parse_row(raw)[column]))
            except (ValueError, IndexError, csv.Error):
                continue
    corrupt = [index for index in indices if index > _MAX_INDEX]
    if corrupt:
        logger.warning(
            "%s: %d indices above %d ignored as corrupt",
            scene_dir.name,
            len(corrupt),
            _MAX_INDEX,
        )
    usable = [index for index in indices if index <= _MAX_INDEX]
    return max(usable, default=-1) + 1


def lock_file(path: Path, wait: bool = True) -> TextIO:
    """path opened and exclusively flocked; closing it releases the lock.

    Without wait, raises BlockingIOError if another process holds it.
    Opened read-only, so locking an existing file needs no write access.
    """
    file = os.fdopen(
        os.open(path, os.O_RDONLY | os.O_CREAT, 0o644), encoding="utf-8"
    )
    try:
        fcntl.flock(
            file, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB
        )
    except BaseException:
        file.close()
        raise
    return file


def slugify(title: str) -> str:
    """A folder name from a title: lower-case ASCII words joined by -."""
    text = title.lower()
    for umlaut, spelled in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(umlaut, spelled)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore")
    return re.sub(r"[^a-z0-9]+", "-", text.decode()).strip("-") or "szene"


def _write_atomic(path: Path, text: str) -> None:
    tmp = _write_temp(path.parent, text.encode("utf-8"))
    tmp.replace(path)
    fsync_dir(path.parent)


def _write_temp(folder: Path, data: bytes) -> Path:
    """A new uniquely named file in folder with data, fsynced.

    Not tempfile: it would create the file readable by its owner only.
    """
    tmp = folder / f".{uuid.uuid4().hex}.tmp"
    with tmp.open("xb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    return tmp


def fsync_dir(path: Path) -> None:
    """Make the renames and links in a folder durable."""
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _csv_line(fields: Sequence[object]) -> bytes:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerow(fields)
    return buffer.getvalue().encode("utf-8")


def _scene_toml(meta: SceneMeta) -> str:
    lines = [f"title = {_toml_string(meta.title)}"]
    if meta.description is not None:
        lines.append(f"description = {_toml_string(meta.description)}")
    if meta.order is not None:
        lines.append(f"order = {meta.order}")
    lines.append(f"live = {'true' if meta.live else 'false'}")
    # Only when true, so the files of visible scenes stay as they were.
    if meta.hidden:
        lines.append("hidden = true")
    if meta.paused:
        lines.append("paused = true")
    lines.append(f"interval_s = {float(meta.interval_s)!r}")
    if meta.crop is not None:
        crop = meta.crop
        lines.append(
            f"crop = {{ left = {crop.left}, top = {crop.top}, "
            f"right = {crop.right}, bottom = {crop.bottom} }}"
        )
    if meta.start_wall is not None:
        start = _toml_string(meta.start_wall.isoformat())
        lines.append(f"start_wall = {start}")
    return "\n".join(lines) + "\n"


def _toml_string(text: str) -> str:
    """A TOML basic string: quote, backslash and control chars escaped."""
    parts = []
    for char in text:
        if char in '"\\':
            parts.append("\\" + char)
        elif ord(char) < 0x20 or ord(char) == 0x7F:
            parts.append(f"\\u{ord(char):04X}")
        else:
            parts.append(char)
    return '"' + "".join(parts) + '"'


# --- Readers ---------------------------------------------------------------


def read_scene_meta(path: Path) -> SceneMeta:
    """Read a scene.toml; raises SceneError if missing or invalid.

    Unknown keys are ignored, so a newer format stays readable.
    """
    try:
        with path.open("rb") as file:
            data = tomllib.load(file)
    except FileNotFoundError as error:
        raise SceneError(f"{path.name} missing") from error
    except (OSError, ValueError) as error:
        raise SceneError(f"{path.name}: {error}") from error
    try:
        interval_s = float(_typed(data, "interval_s", int, float))
        if not (math.isfinite(interval_s) and interval_s > 0):
            raise ValueError(f"interval_s must be positive: {interval_s}")
        title = _typed(data, "title", str)
        live = _typed(data, "live", bool)
    except (ValueError, OverflowError) as error:
        raise SceneError(f"{path.name}: {error}") from error
    # A bad optional key costs only that key, not the whole scene (S10).
    optional = {}
    for key, kinds, convert in (
        ("description", (str,), None),
        ("order", (int,), None),
        ("crop", (dict,), _crop),
        ("start_wall", (str, datetime), _start_wall),
        ("hidden", (bool,), None),
        ("paused", (bool,), None),
    ):
        if key in data:
            try:
                value = _typed(data, key, *kinds)
                optional[key] = convert(value) if convert else value
            except ValueError as error:
                logger.warning("%s: %s ignored: %s", path, key, error)
    return SceneMeta(title, live, interval_s, **optional)


def read_data_version(data_dir: Path) -> int | None:
    """The number in VERSION, None if there is none.

    Raises ValueError if it holds no number.
    """
    try:
        text = (data_dir / VERSION_FILE).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        return int(text.strip())
    except ValueError:
        raise ValueError(
            f"{data_dir / VERSION_FILE} holds no version number: {text!r}"
        ) from None


def capture_interval(interval_s: float) -> float:
    """The interval the recorder captures at: interval_s within the bounds."""
    return min(max(interval_s, MIN_INTERVAL_S), MAX_INTERVAL_S)


def read_recorder_status(data_dir: Path) -> dict[str, Any] | None:
    """recorder-status.json; None if missing, empty or not a JSON object.

    Its values may be stale, missing or of any type: check each one.
    """
    try:
        text = (data_dir / STATUS_FILE).read_text(encoding="utf-8")
        status = json.loads(text)
    except (OSError, ValueError):
        return None
    return status if isinstance(status, dict) else None


def _typed(
    table: dict[str, Any], key: str, *kinds: type, optional: bool = False
) -> Any:
    """table[key], checked against the exact types (a bool is no int)."""
    if key not in table:
        if optional:
            return None
        raise ValueError(f"{key} missing")
    value = table[key]
    if type(value) not in kinds:
        raise ValueError(f"{key}: unexpected value {value!r}")
    return value


def _crop(table: dict[str, Any]) -> Crop:
    insets = {}
    for side in ("left", "top", "right", "bottom"):
        value = _typed(table, side, int, optional=True) or 0
        if value < 0:
            raise ValueError(f"crop {side} is negative: {value}")
        insets[side] = value
    return Crop(**insets)


def _start_wall(value: str | datetime) -> datetime:
    # TOML has its own datetime type; an unquoted one is just as clear.
    return _usable_time(
        datetime.fromisoformat(value) if isinstance(value, str) else value
    )


def _usable_time(when: datetime) -> datetime:
    """when, if it converts to a timestamp; ordering needs one (L1)."""
    try:
        when.timestamp()
    except (OverflowError, OSError, ValueError) as error:
        raise ValueError(f"time out of range: {when.isoformat()}") from error
    return when


def _check_file_name(name: str) -> None:
    """A plain file name inside the scene folder, never a path elsewhere."""
    # A newline would split the line in frames.csv.
    if not name or Path(name).name != name or "\n" in name:
        raise ValueError(f"bad file name: {name!r}")


def _parse_row(raw: bytes) -> list[str]:
    rows = list(csv.reader([raw.decode("utf-8")]))
    return rows[0] if rows else []


def _parse_frame(raw: bytes, header: list[str]) -> FrameEntry:
    """One frames.csv line; raises ValueError if malformed."""
    row = _parse_row(raw)
    if len(row) != len(header):
        raise ValueError(f"{len(row)} fields, header has {len(header)}")
    fields = dict(zip(header, row))
    elapsed = float(fields["elapsed_s"]) if fields["elapsed_s"] else None
    if elapsed is not None and not math.isfinite(elapsed):
        raise ValueError(f"elapsed_s not finite: {elapsed}")
    wall = fields["wall"]
    name = fields["file"]
    _check_file_name(name)
    return FrameEntry(
        index=int(fields["index"]),
        file=name,
        elapsed_s=elapsed,
        wall=_usable_time(datetime.fromisoformat(wall)) if wall else None,
        wall_confirmed=_flag(fields["wall_confirmed"]),
        gap_before=_flag(fields["gap_before"]),
    )


def _flag(text: str) -> bool:
    if text not in ("0", "1"):
        raise ValueError(f"flag must be 0 or 1: {text!r}")
    return text == "1"


class _FileSig(NamedTuple):
    ino: int
    size: int
    mtime_ns: int


def _signature(path: Path) -> _FileSig | None:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return _FileSig(stat.st_ino, stat.st_size, stat.st_mtime_ns)


class Scene:  # pylint: disable=too-many-instance-attributes
    """A scene folder in memory: its meta and the frames that can be shown.

    frames holds the lines of frames.csv whose JPEG exists, in file order;
    a frame's position in this list is its index for the director.
    generation grows with every full read of frames.csv, not with appended
    lines: a position may then hold another frame than before.
    since_start holds each frame's shown seconds since the recording
    start (L8), built with frames so the render thread only looks it up.
    """

    def __init__(self, path: Path) -> None:
        """Load the folder; raises SceneError if scene.toml is unusable."""
        self.path = path
        self.frames: list[FrameEntry] = []
        self.since_start: list[float | None] = []
        # Shown minus elapsed seconds at the last confirmed frame (L8).
        self._correction = 0.0
        self._meta_sig = _signature(path / SCENE_FILE)
        self.meta = read_scene_meta(path / SCENE_FILE)
        self._frames_sig: _FileSig | None = None
        # Bytes of frames.csv consumed so far: complete lines only.
        self._offset = 0
        # The last of those lines, to tell an append from a rewrite.
        self._tail = b""
        self._header: list[str] | None = None
        self._line_number = 0
        self.generation = 0
        self._read_frames()

    @property
    def id(self) -> str:
        """The scene id, which is the folder name (slug)."""
        return self.path.name

    @property
    def frames_mtime(self) -> float:
        """Modification time of frames.csv in seconds, 0 without one."""
        sig = self._frames_sig
        return 0.0 if sig is None else sig.mtime_ns / 1e9

    def frame_path(self, index: int) -> Path:
        """Path of the JPEG at a position in frames."""
        return self.path / self.frames[index].file

    def reload_if_changed(self) -> bool:
        """Pick up changes on disk after a cheap stat; True if any.

        Lines appended to frames.csv are read from where the last read
        stopped. A shrunk or replaced file is read again in full. Raises
        SceneError if scene.toml became unusable.
        """
        changed = False
        meta_sig = _signature(self.path / SCENE_FILE)
        if meta_sig != self._meta_sig:
            meta = read_scene_meta(self.path / SCENE_FILE)
            changed = meta != self.meta
            start_changed = meta.start_wall != self.meta.start_wall
            self.meta, self._meta_sig = meta, meta_sig
            if start_changed:
                self.since_start = self._times(self.frames, 0.0)
        return self._read_frames() or changed

    def _read_frames(self) -> bool:
        old, sig = self._frames_sig, _signature(self.path / FRAMES_FILE)
        if sig == old:
            return False
        if (
            old
            and sig
            and sig.ino == old.ino
            and sig.size > old.size
            and self._tail_intact()
        ):
            new = self._with_jpeg(self._read_lines(), self._has_file)
            # Times first: the render thread looks up a frame's time only
            # for an index both lists hold.
            self.since_start.extend(self._times(new, self._correction))
            self.frames.extend(new)
            changed = bool(new)
        else:
            previous = self.frames
            self.generation += 1
            self._offset, self._header, self._line_number = 0, None, 0
            self._tail = b""
            frames = []
            if sig is not None:
                lines = self._read_lines()
                # Listed after reading: the recorder renames each JPEG
                # before appending its line, so every line read has its
                # JPEG in this listing. One listing, not a stat per frame.
                names = set(os.listdir(self.path))
                frames = self._with_jpeg(lines, names.__contains__)
            self.since_start = self._times(frames, 0.0)
            self.frames = frames
            changed = self.frames != previous
        # Only after a successful read, so a failed one is tried again.
        self._frames_sig = sig
        return changed

    def _times(
        self, entries: list[FrameEntry], correction: float
    ) -> list[float | None]:
        """L8: the shown seconds since the start, never running backwards.

        A confirmed frame shows its wall time since the start. elapsed_s
        lags behind by an outage counted without a confirmed clock, so a
        later unconfirmed frame adds the lag of the confirmed one before
        it: elapsed_s alone could show an earlier day than that frame.
        """
        start, times = self.meta.start_wall, []
        for entry in entries:
            shown = _wall_since_start(start, entry)
            if shown is None:
                if entry.elapsed_s is not None:
                    shown = entry.elapsed_s + correction
            elif entry.elapsed_s is not None:
                correction = shown - entry.elapsed_s
            times.append(shown)
        self._correction = correction
        return times

    def _has_file(self, name: str) -> bool:
        return (self.path / name).is_file()

    def _tail_intact(self) -> bool:
        """Whether the last line read still ends where reading stopped.

        Same inode and a larger size can also be a file rewritten in place
        or a recreated folder that got the old inode back.
        """
        with (self.path / FRAMES_FILE).open("rb") as file:
            file.seek(self._offset - len(self._tail))
            return file.read(len(self._tail)) == self._tail

    def _read_lines(self) -> list[FrameEntry]:
        """Parse the complete lines after the offset.

        A partial last line waits for a later call, once it is complete.
        """
        with (self.path / FRAMES_FILE).open("rb") as file:
            file.seek(self._offset)
            data = file.read()
        complete = data[: data.rfind(b"\n") + 1]
        self._offset += len(complete)
        if complete:
            self._tail = complete[complete.rfind(b"\n", 0, -1) + 1 :]
        entries = []
        for raw in complete.split(b"\n")[:-1]:
            self._line_number += 1
            if self._header is None:
                self._header = _parse_header(raw)
                continue
            try:
                entry = _parse_frame(raw, self._header)
            except (ValueError, csv.Error) as error:
                logger.warning(
                    "%s: line %d of %s skipped: %s",
                    self.id,
                    self._line_number,
                    FRAMES_FILE,
                    error,
                )
                continue
            entries.append(entry)
        return entries

    def _with_jpeg(
        self, entries: list[FrameEntry], exists: Callable[[str], bool]
    ) -> list[FrameEntry]:
        kept = [entry for entry in entries if exists(entry.file)]
        if len(kept) < len(entries):
            logger.warning(
                "%s: %d frame lines without their JPEG dropped",
                self.id,
                len(entries) - len(kept),
            )
        return kept


def _parse_header(raw: bytes) -> list[str]:
    try:
        header = _parse_row(raw)
    except (ValueError, csv.Error) as error:
        raise SceneError(f"{FRAMES_FILE} header: {error}") from error
    lacking = [name for name in FRAME_COLUMNS if name not in header]
    if lacking:
        raise SceneError(f"{FRAMES_FILE} header lacks {lacking}")
    return header


def load_scene(path: Path) -> Scene:
    """Load a scene folder; raises SceneError if scene.toml is unusable."""
    return Scene(path)


def _first_frame(scene_dir: Path) -> FrameEntry | None:
    """The first frame a Scene of this folder would hold, None without one.

    Reads frames.csv only up to that frame: a complete line that parses
    and whose JPEG exists, as Scene keeps them. Raises SceneError for a
    header Scene refuses, OSError if the file cannot be read.
    """
    try:
        file = (scene_dir / FRAMES_FILE).open("rb")
    except FileNotFoundError:
        return None
    with file:
        header = None
        for raw in file:
            if not raw.endswith(b"\n"):
                return None  # a partial last line, as Scene leaves it
            raw = raw[:-1]
            if header is None:
                header = _parse_header(raw)
                continue
            try:
                entry = _parse_frame(raw, header)
            except (ValueError, csv.Error):
                continue
            if (scene_dir / entry.file).is_file():
                return entry
    return None


# --- Catalog ---------------------------------------------------------------


class NewestFrameAge:  # pylint: disable=too-few-public-methods
    """Age of the live scene's newest frame on the player's own clock (L6).

    Counted from when the player first saw it: the scene's frame count grew
    or the recorder's last_capture_index changed. Until the first such
    sighting the caller's estimate stands in. No wall clock is trusted
    beyond that estimate, which compares two times of the same clock.
    """

    def __init__(self) -> None:
        self._scene_id: str | None = None
        self._frame_count = 0
        self._capture_index: int | None = None
        self._seen_at: float | None = None

    def update(  # pylint: disable=too-many-arguments
        self,
        scene_id: str,
        frame_count: int,
        capture_index: int | None,
        now: float,
        estimate_s: float,
    ) -> float:
        """The age at now, from the live scene as it is now.

        capture_index is None when the status names no frame of this scene.
        """
        if scene_id != self._scene_id:
            self._scene_id, self._seen_at = scene_id, None
            self._capture_index = capture_index
        elif frame_count > self._frame_count or capture_index not in (
            None,
            self._capture_index,
        ):
            self._seen_at = now
        self._frame_count = frame_count
        if capture_index is not None:
            self._capture_index = capture_index
        return estimate_s if self._seen_at is None else now - self._seen_at


class Catalog:  # pylint: disable=too-many-instance-attributes
    """The director's catalog of the scenes in a data folder.

    The constructor and refresh() read the disk; scenes() and frame_time()
    only read memory. Problems are logged when they first appear.
    recorder_status and live_age_s are as the last refresh() found them.
    clock is monotonic, wall_clock the system clock; both for tests.
    Hidden scenes are left out (S11) unless include_hidden, which the web
    interface sets; live_age_s follows the live scene either way.
    """

    def __init__(
        self,
        data_dir: Path,
        *,
        live_frisch_intervalle: float = Params.live_frisch_intervalle,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        include_hidden: bool = False,
    ) -> None:
        self._data_dir = data_dir
        self._include_hidden = include_hidden
        self._scenes_dir = data_dir / SCENES_DIR
        self._scenes: dict[str, Scene] = {}
        self._infos: tuple[SceneInfo, ...] = ()
        self._problems: set[str] = set()
        self._live_frisch_intervalle = live_frisch_intervalle
        self._clock = clock
        self._wall_clock = wall_clock
        self._newest_age = NewestFrameAge()
        self.recorder_status: dict[str, Any] | None = None
        # Seconds since the live scene's newest frame; None without one.
        self.live_age_s: float | None = None
        _check_version(data_dir)
        self.refresh()

    def scenes(self) -> Sequence[SceneInfo]:
        """The scenes in display order, live scene first (L1)."""
        return self._infos

    def frame_time(self, scene_id: str, index: int) -> FrameTime | None:
        """Time info of a frame, None without a known elapsed time."""
        scene = self._scenes.get(scene_id)
        # Bound once: a full reload in the background thread may replace
        # the lists between the check and the lookup.
        frames = scene.frames if scene is not None else []
        times = scene.since_start if scene is not None else []
        if not 0 <= index < min(len(frames), len(times)):
            return None
        entry, since_start = frames[index], times[index]
        if since_start is None:
            return None
        return FrameTime(since_start, entry.wall, entry.wall_confirmed)

    def scene(self, scene_id: str) -> Scene | None:
        """The loaded scene with this id, for frame paths and live reloads."""
        return self._scenes.get(scene_id)

    def refresh(self) -> None:
        """Rescan the scenes folder and reload the scenes that changed."""
        problems: set[str] = set()
        try:
            folders = sorted(
                p
                for p in self._scenes_dir.iterdir()
                if p.is_dir() and not p.name.startswith(".")
            )
        except OSError as error:
            # Keep what is loaded: a passing error must not empty the show.
            # The status and the freshness are still reread below (L6).
            problems.add(f"scenes not listed, kept as they were: {error}")
        else:
            self._reload(folders, problems)
        self.recorder_status = read_recorder_status(self._data_dir)
        self._infos = self._build_infos(problems)
        self._report(problems)

    def _reload(self, folders: list[Path], problems: set[str]) -> None:
        slugs = {path.name for path in folders}
        for slug in self._scenes.keys() - slugs:
            del self._scenes[slug]
        for path in folders:
            try:
                if path.name in self._scenes:
                    self._scenes[path.name].reload_if_changed()
                else:
                    self._scenes[path.name] = load_scene(path)
            except (SceneError, OSError) as error:
                self._scenes.pop(path.name, None)
                problems.add(f"scene {path.name} skipped: {error}")  # S10

    def _report(self, problems: set[str]) -> None:
        """Log the problems that are new since the last refresh."""
        for message in sorted(problems - self._problems):
            logger.warning(message)
        self._problems = problems

    def _build_infos(self, problems: set[str]) -> tuple[SceneInfo, ...]:
        live = _live_scene(list(self._scenes.values()), problems)
        self.live_age_s = None
        fresh = live is not None and self._live_fresh(live)
        shown = []
        for scene in self._scenes.values():
            if scene.meta.hidden and not self._include_hidden:
                continue  # S11
            # A live scene without frames still counts: it gets frames (L7).
            if scene.frames or scene is live:
                shown.append(scene)
            else:
                problems.add(f"scene {scene.id} skipped: no readable frames")
        shown.sort(key=lambda scene: _sort_key(scene, scene is live))
        return tuple(
            _info(scene, scene is live, fresh and scene is live)
            for scene in shown
        )

    def _live_fresh(self, live: Scene) -> bool:
        """L6: the newest frame is younger than LIVE_FRISCH."""
        status = self.recorder_status or {}
        index = status.get("last_capture_index")
        if (
            status.get("live_scene") != live.id
            or isinstance(index, bool)
            or not isinstance(index, int)
        ):
            index = None
        age = self._newest_age.update(
            live.id,
            len(live.frames),
            index,
            self._clock(),
            # One clock on both sides, so it need not be confirmed.
            self._wall_clock() - live.frames_mtime,
        )
        self.live_age_s = age if live.frames else None
        interval = capture_interval(live.meta.interval_s)
        return age < self._live_frisch_intervalle * interval


def _check_version(data_dir: Path) -> None:
    path = data_dir / VERSION_FILE
    try:
        text = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        logger.warning("%s missing, loading anyway", path)
        return
    except OSError as error:
        logger.warning("%s unreadable, loading anyway: %s", path, error)
        return
    if text != str(FORMAT_VERSION):
        # A rolled-back player must still read data a newer one migrated.
        logger.warning(
            "%s is %r, this player knows %d; loading anyway",
            path,
            text,
            FORMAT_VERSION,
        )


def pick_live(frames_mtimes: dict[str, float]) -> str | None:
    """L1: of the scenes flagged live, the slug of the one that stays live.

    The one whose frames.csv changed last (0 for a missing one, the
    oldest); a tie goes to the slug first in order. Recorder and catalog
    both choose by this, from inputs a stat gives, so they never disagree.
    """
    return min(
        frames_mtimes,
        key=lambda slug: (-frames_mtimes[slug], slug),
        default=None,
    )


def _live_scene(scenes: list[Scene], problems: set[str]) -> Scene | None:
    """The one live scene (L1), as pick_live() chooses it."""
    marked = {scene.id: scene for scene in scenes if scene.meta.live}
    slug = pick_live({s.id: s.frames_mtime for s in marked.values()})
    if slug is None:
        return None
    if len(marked) > 1:
        others = ", ".join(s for s in marked if s != slug)
        problems.add(f"several live scenes: {slug} stays live, not {others}")
    return marked[slug]


def _sort_key(scene: Scene, is_live: bool) -> tuple[Any, ...]:
    """L1: live first, then order, then start time, then slug."""
    first = scene.frames[0] if scene.frames else None
    return _order_key(scene.id, scene.meta, first, is_live)


def _order_key(
    slug: str, meta: SceneMeta, first: FrameEntry | None, is_live: bool
) -> tuple[Any, ...]:
    """_sort_key() from what it reads: the meta and the first frame."""
    order = meta.order
    start = meta.start_wall
    if start is None and first is not None:
        start = first.wall
    return (
        not is_live,
        order is None,
        order or 0,
        start is None,
        0.0 if start is None else start.timestamp(),
        slug,
    )


def _wall_since_start(
    start: datetime | None, entry: FrameEntry
) -> float | None:
    """Seconds from the recording start to a frame on the confirmed clock.

    None unless the start and the frame's wall time are both confirmed.
    After a restart with an unconfirmed clock elapsed_s lags behind (L8);
    a confirmed clock next to a day count that lags would be wrong.
    """
    if start is None or not entry.wall_confirmed or entry.wall is None:
        return None
    # Timestamps, not datetimes: two times sharing one tzinfo subtract as
    # naive ones, an hour off across a DST change. A clock corrected back
    # a little after the start must not give day 0.
    return max(0.0, entry.wall.timestamp() - start.timestamp())


def _info(scene: Scene, is_live: bool, live_fresh: bool) -> SceneInfo:
    duration = None
    times = scene.since_start
    if times:
        first, duration = times[0], times[-1]
        # Without a start the first frame stands in for it.
        if scene.meta.start_wall is None:
            duration = None if None in (first, duration) else duration - first
    return SceneInfo(
        id=scene.id,
        title=scene.meta.title,
        description=scene.meta.description,
        frame_count=len(scene.frames),
        is_live=is_live,
        live_fresh=live_fresh,
        real_duration_s=duration,
        hidden=scene.meta.hidden,
    )


# --- Scene meta updates ----------------------------------------------------
# The web interface and the recorder are separate processes that both
# rewrite scene.toml. Each update reads it again under the meta lock, so
# neither writes back an old copy over the other's change.

# The keys the web interface may change, with their exact types.
_UPDATABLE = {
    "title": (str,),
    "description": (str, type(None)),
    "order": (int, type(None)),
    "hidden": (bool,),
    "interval_s": (int, float),
    "live": (bool,),
}
# The keys an ending may change on the scene it ends (L11).
_ENDING = ("title", "description", "hidden")


def update_scene_meta(scene_dir: Path, **changes: Any) -> SceneMeta:
    """Change keys of a scene's scene.toml; returns the meta as written.

    live can only be switched off: going live must stop every other scene
    (L1), which only new_scene() does. A plain write of the keys given:
    ending a recording with its pause and place (L10, L11) is end_live()'s.
    Raises ValueError for any other key, a wrong type, an empty title or an
    interval out of bounds.
    """
    changes = _checked_changes(changes, _UPDATABLE)
    # Resolved, as the parent of a relative path like "a" is not the data dir.
    with lock_file(scene_dir.resolve().parent.parent / META_LOCK):
        meta = replace(read_scene_meta(scene_dir / SCENE_FILE), **changes)
        write_scene_meta(scene_dir, meta)
    return meta


def set_scene_order(
    data_dir: Path, ids: Sequence[str], listed: Sequence[str] | None = None
) -> None:
    """Number the scenes 1, 2, … in the order of ids (L1).

    ids must hold each scene the catalog lists, hidden ones included,
    exactly once, else ValueError: a scene left out would keep an old
    number among the new ones. listed: those ids from a catalog the caller
    just refreshed; without it catalog_order() lists them. Listed before
    taking the lock either way, so the recorder never waits on a listing.
    """
    if listed is None:
        listed = catalog_order(data_dir)
    if len(set(ids)) != len(ids) or set(ids) != set(listed):
        raise ValueError(
            f"order must name each scene once: {sorted(listed)},"
            f" got {list(ids)}"
        )
    with lock_file(data_dir / META_LOCK):
        _number(data_dir, ids)


def stop_live(
    data_dir: Path,
    listed: Sequence[str] | None = None,
    *,
    scene: str | None = None,
    **changes: Any,
) -> str | None:
    """End the recording; the id that was recording, if any.

    As end_live() does it, with changes (title, description, hidden)
    checked as update_scene_meta() checks them, else ValueError before any
    write. scene: the id the caller means to end; if another scene is
    recording, NotRecording is raised under the lock and nothing written,
    so the fields meant for one scene never land on another. listed: as
    for end_live(); without it catalog_order() lists them, before the lock
    is taken.
    """
    changes = _checked_changes(changes, _ENDING)
    if listed is None:
        listed = catalog_order(data_dir)
    with lock_file(data_dir / META_LOCK):
        if scene is not None:
            recording = _recording(_flagged_live(data_dir))
            if recording is not None and recording != scene:
                raise NotRecording(f"{scene} is not recording, {recording} is")
        return end_live(data_dir, listed, **changes)


def end_live(
    data_dir: Path, listed: Sequence[str], **changes: Any
) -> str | None:
    """Switch off live and paused on every live scene; hold the meta lock.

    How a recording ends (L11), for stop_live() and new_scene()
    alike. The scene that was recording, which pick_live() chooses as
    recorder and catalog do (L1), also takes the checked changes and
    becomes the first scene that is not live: order 1, the others 2, 3, …
    as _place_others() numbers them. listed: the ids in the catalog's
    display order, hidden ones included, as catalog_order() gives them.
    Returns the id that was recording, None if none was.

    Written so a crash at any point leaves at most one scene live: first
    the other live ones are switched off, then the others numbered, the
    recording one last. Until that last write it is still live, so a
    new_scene() cut short leaves it recording. Only these live writes
    raise; numbering the others is best effort.
    """
    live = _flagged_live(data_dir)
    scene_id = _recording(live)
    for name, (scene_dir, meta, _) in live.items():
        if name != scene_id:
            write_scene_meta(scene_dir, replace(meta, live=False, paused=False))
            logger.info("scene %s is no longer live", name)
    if scene_id is None:
        return None
    _place_others(data_dir, scene_id, listed)
    scene_dir, meta, _ = live[scene_id]
    write_scene_meta(
        scene_dir,
        replace(meta, live=False, paused=False, order=1, **changes),
    )
    logger.info("scene %s is no longer live", scene_id)
    return scene_id


def _place_others(data_dir: Path, ended: str, listed: Sequence[str]) -> None:
    """Number the scenes but ended 2, 3, …; hold the meta lock (L11).

    In the order of their order as read now, so a reorder made after the
    listing is kept; ties and scenes without one stay in listed order.
    A scene with frames made after the listing comes after them. First
    the scenes whose number falls (none counts as falling) are written,
    from the first to the last, then those whose number grows, from the
    last to the first: as the sort leaves the old orders of the listed
    ones rising, a crash midway keeps them in order. Best effort: a
    scene that cannot be read or written keeps its order, with a warning,
    and the ending goes on (P7).
    """
    scenes_dir = data_dir / SCENES_DIR
    metas: dict[str, SceneMeta] = {}
    for slug in listed:
        if slug == ended:
            continue
        try:
            metas[slug] = read_scene_meta(scenes_dir / slug / SCENE_FILE)
        except SceneError as error:
            logger.warning("scene %s not placed: %s", slug, error)
    ids = sorted(
        metas, key=lambda s: (metas[s].order is None, metas[s].order or 0)
    )
    ids += _unlisted(data_dir, {*listed, ended}, metas)
    numbered = list(enumerate(ids, start=2))
    falling = [
        (number, slug)
        for number, slug in numbered
        if metas[slug].order is None or metas[slug].order > number
    ]
    growing = [
        (number, slug)
        for number, slug in numbered
        if metas[slug].order is not None and metas[slug].order < number
    ]
    for number, slug in falling + growing[::-1]:
        try:
            write_scene_meta(
                scenes_dir / slug, replace(metas[slug], order=number)
            )
        except OSError as error:
            logger.warning("scene %s not placed: %s", slug, error)


def _unlisted(
    data_dir: Path, listed: Collection[str], metas: dict[str, SceneMeta]
) -> list[str]:
    """Scenes with frames that listed lacks, in catalog order; their metas.

    A frameless one, like the scene new_scene() is making, is not shown,
    so it needs no number.
    """
    keys = {}
    try:
        folders = sorted((data_dir / SCENES_DIR).iterdir())
    except OSError:
        return []
    for folder in folders:
        if folder.name in listed or folder.name.startswith("."):
            continue
        try:
            meta = read_scene_meta(folder / SCENE_FILE)
            first = _first_frame(folder)
        except (SceneError, OSError):
            continue
        if first is not None:
            metas[folder.name] = meta
            keys[folder.name] = _order_key(folder.name, meta, first, False)
    return sorted(keys, key=keys.__getitem__)


def catalog_order(data_dir: Path) -> list[str]:
    """The ids a new catalog lists, hidden ones included, in its order.

    Without building one: the order needs only each scene.toml and the
    first frame (L1: a scene without start_wall starts at it, one without
    frames is not listed unless live), so frames.csv is read up to that.
    Call it before taking the meta lock all the same.
    """
    try:
        folders = sorted(
            path
            for path in (data_dir / SCENES_DIR).iterdir()
            if path.is_dir() and not path.name.startswith(".")
        )
    except OSError:
        return []
    loaded = {}
    for folder in folders:
        try:  # what the catalog skips (S10)
            meta = read_scene_meta(folder / SCENE_FILE)
            sig = _signature(folder / FRAMES_FILE)
            first = None if sig is None else _first_frame(folder)
        except (SceneError, OSError):
            continue
        mtime = 0.0 if sig is None else sig.mtime_ns / 1e9
        loaded[folder.name] = (meta, first, mtime)
    live = pick_live(
        {slug: mtime for slug, (meta, _, mtime) in loaded.items() if meta.live}
    )
    keys = {
        slug: _order_key(slug, meta, first, slug == live)
        for slug, (meta, first, _) in loaded.items()
        if first is not None or slug == live
    }
    return sorted(keys, key=keys.__getitem__)


def pause_live(data_dir: Path, paused: bool) -> str | None:
    """Pause or resume the recording scene (L10); its id, None if none.

    Picked and written under one lock, as retime_live() does. A scene
    that already is as asked is not written again.
    """
    with lock_file(data_dir / META_LOCK):
        live = _flagged_live(data_dir)
        scene_id = _recording(live)
        if scene_id is None:
            return None
        scene_dir, meta, _ = live[scene_id]
        if meta.paused != paused:
            write_scene_meta(scene_dir, replace(meta, paused=paused))
            logger.info(
                "scene %s %s", scene_id, "paused" if paused else "resumed"
            )
    return scene_id


def live_scenes(data_dir: Path) -> list[tuple[Path, SceneMeta]]:
    """The scenes flagged live, read from their scene.toml files alone.

    Not the catalog: it reads every frame of every scene, which would cost
    the player (P5). The one pick_live() chooses comes first.
    """
    live, mtimes = {}, {}
    try:
        folders = list((data_dir / SCENES_DIR).iterdir())
    except FileNotFoundError:
        return []
    for folder in folders:
        if folder.name.startswith("."):
            continue
        try:
            meta = read_scene_meta(folder / SCENE_FILE)
        except SceneError:
            continue  # not a scene the catalog loads, so not live either
        if not meta.live:
            continue
        try:
            # As the catalog computes it, so both choose alike.
            mtime = (folder / FRAMES_FILE).stat().st_mtime_ns / 1e9
        except FileNotFoundError:
            mtime = 0.0
        except OSError:
            continue
        live[folder.name], mtimes[folder.name] = (folder, meta), mtime
    first = pick_live(mtimes)
    return sorted(live.values(), key=lambda scene: scene[0].name != first)


def new_scene(
    data_dir: Path,
    title: str,
    interval_s: float = DEFAULT_INTERVAL_S,
    *,
    description: str | None = None,
    listed: Sequence[str] | None = None,
) -> str:
    """Create a scene and make it the only live one (L1); returns its id.

    The new scene goes live only after all others stopped being live, so a
    crash in between leaves no live scene, never two. The recording ends
    as end_live() ends it: no longer paused (L10) and placed first after
    the new one (L11). listed: the scenes in the catalog's order, as for
    end_live(); without it catalog_order() lists them, before the lock is
    taken. The new scene starts unpaused. If the ending fails, the new
    folder is removed again and the error raised on.
    """
    if not (math.isfinite(interval_s) and interval_s > 0):
        raise ValueError(f"interval must be positive: {interval_s}")
    scenes_dir = data_dir / SCENES_DIR
    if listed is None:
        # Without a scenes folder there is nothing to list or warn about.
        listed = catalog_order(data_dir) if scenes_dir.exists() else []
    scenes_dir.mkdir(parents=True, exist_ok=True)
    # Under the lock, so the recorder cannot write an old scene.toml back
    # in between and leave two scenes live (L1).
    with lock_file(data_dir / META_LOCK):
        if not (data_dir / VERSION_FILE).exists():
            write_data_version(data_dir)
        slug = slugify(title)
        for number in itertools.count(1):
            scene_dir = scenes_dir / (
                slug if number == 1 else f"{slug}-{number}"
            )
            try:
                scene_dir.mkdir()
                break
            except FileExistsError:
                continue
        meta = SceneMeta(
            title, live=False, interval_s=interval_s, description=description
        )
        write_scene_meta(scene_dir, meta)
        create_frames_file(scene_dir)
        # Not live yet, so the recording that ends is never this one.
        try:
            end_live(data_dir, listed)
        except Exception:
            # Neither live nor with frames: gone, a retry leaves no
            # neu-2, neu-3 behind. Still under the lock, then raised on.
            shutil.rmtree(scene_dir, ignore_errors=True)
            raise
        write_scene_meta(scene_dir, replace(meta, live=True))
        return scene_dir.name


def retime_live(data_dir: Path, interval_s: float) -> str | None:
    """Set the recording scene's capture interval; its id, None if none.

    Picked and written under one lock: a scene that stops being live
    meanwhile (L1) never gets the interval meant for the recording one.
    """
    interval_s = _checked_interval(interval_s)
    with lock_file(data_dir / META_LOCK):
        live = _flagged_live(data_dir)
        scene_id = _recording(live)
        if scene_id is None:
            return None
        scene_dir, meta, _ = live[scene_id]
        write_scene_meta(scene_dir, replace(meta, interval_s=interval_s))
    return scene_id


def _checked_changes(
    changes: dict[str, Any], allowed: Collection[str]
) -> dict[str, Any]:
    """changes as they may be written, else ValueError.

    Only keys in allowed, each with a type of _UPDATABLE; live only to
    false, a title not empty, an interval within bounds. Text that cannot
    be stored as UTF-8 is refused here, before anything is written.
    """
    for key, value in changes.items():
        if key not in allowed:
            raise ValueError(f"{key} cannot be changed")
        if type(value) not in _UPDATABLE[key]:
            raise ValueError(f"{key}: unexpected value {value!r}")
    if changes.get("live"):
        raise ValueError("live can only be switched off")
    for key in ("title", "description"):
        if isinstance(changes.get(key), str):
            changes[key].encode("utf-8")  # UnicodeEncodeError: a ValueError
    if "title" in changes and not changes["title"].strip():
        raise ValueError("title is empty")
    if "interval_s" in changes:
        changes = changes | {
            "interval_s": _checked_interval(changes["interval_s"])
        }
    return changes


def _number(data_dir: Path, ids: Sequence[str]) -> None:
    """Write order 1, 2, … in the order of ids; hold the meta lock.

    A scene that already has its number is not written again.
    """
    for number, scene_id in enumerate(ids, start=1):
        scene_dir = data_dir / SCENES_DIR / scene_id
        meta = read_scene_meta(scene_dir / SCENE_FILE)
        if meta.order != number:
            write_scene_meta(scene_dir, replace(meta, order=number))


def _recording(live: dict[str, tuple[Path, SceneMeta, float]]) -> str | None:
    """Of the scenes _flagged_live() found, the one recording (L1)."""
    return pick_live({name: mtime for name, (_, _, mtime) in live.items()})


def _flagged_live(data_dir: Path) -> dict[str, tuple[Path, SceneMeta, float]]:
    """Each scene flagged live: folder, meta and frames.csv mtime.

    Call it holding the meta lock, so what it read is still true.
    """
    live = {}
    try:
        folders = sorted((data_dir / SCENES_DIR).iterdir())
    except FileNotFoundError:
        folders = []  # no scene was ever made
    for scene_dir in folders:
        if scene_dir.name.startswith("."):
            continue
        try:
            meta = read_scene_meta(scene_dir / SCENE_FILE)
        except SceneError:
            continue  # not a scene the catalog loads, so not live either
        if meta.live:
            sig = _signature(scene_dir / FRAMES_FILE)
            mtime = 0.0 if sig is None else sig.mtime_ns / 1e9
            live[scene_dir.name] = (scene_dir, meta, mtime)
    return live


def _checked_interval(interval_s: float) -> float:
    """interval_s as a float within bounds, else ValueError."""
    try:
        interval_s = float(interval_s)
    except OverflowError:  # a JSON int too large for a float
        raise ValueError("interval_s is too large") from None
    if not MIN_INTERVAL_S <= interval_s <= MAX_INTERVAL_S:
        raise ValueError(
            f"interval_s must be {MIN_INTERVAL_S} to {MAX_INTERVAL_S} s:"
            f" {interval_s}"
        )
    return interval_s
