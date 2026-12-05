"""Whether the system clock is confirmed in this boot (L9).

The Pi has no battery clock. Once network time or the phone confirmed
the clock, it stays good until the next reboot, even when
NTPSynchronized drops hours after the last sync without network. A marker
file with the boot id holds the confirmation for that long
(docs/data-format.md).
"""

import errno
import json
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from zeitmaschine.core.scenes.format import write_atomic

BOOT_ID_PATH = Path("/proc/sys/kernel/random/boot_id")
CLOCK_MARKER_FILE = "clock-confirmed.json"
MARKER_SOURCES = ("ntp", "phone")
TIMEDATECTL_TIMEOUT_S = 2.0


def boot_id(path: Path = BOOT_ID_PATH) -> str | None:
    """The id of this boot; None where there is none (macOS)."""
    try:
        return path.read_text(encoding="utf-8").strip() or None
    except (OSError, ValueError):
        return None


@dataclass(frozen=True)
class ClockMarker:
    """clock-confirmed.json: who confirmed the clock in which boot, when."""

    boot_id: str
    source: str
    wall: datetime


def read_marker(data_dir: Path) -> ClockMarker | None:
    """The marker; None if missing, unreadable or not a marker."""
    try:
        content = json.loads(
            (data_dir / CLOCK_MARKER_FILE).read_text(encoding="utf-8")
        )
        marker = ClockMarker(
            content["boot_id"],
            content["source"],
            datetime.fromisoformat(content["wall"]),
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not (
        isinstance(marker.boot_id, str)
        and marker.boot_id
        and marker.source in MARKER_SOURCES
        and marker.wall.utcoffset() is not None
    ):
        return None
    return marker


def write_marker(
    data_dir: Path, boot: str, source: str, wall: datetime
) -> None:
    """Replace the marker atomically; raises OSError, or ValueError for
    what read_marker would refuse."""
    if not boot or source not in MARKER_SOURCES or wall.utcoffset() is None:
        raise ValueError(f"bad marker: {boot!r}, {source!r}, {wall!r}")
    content = {"boot_id": boot, "source": source, "wall": wall.isoformat()}
    write_atomic(
        data_dir / CLOCK_MARKER_FILE, json.dumps(content, indent=2) + "\n"
    )


def clock_confirmed(  # pylint: disable=too-many-arguments
    data_dir: Path,
    boot: str | None,
    *,
    failed: Callable[[OSError], object],
    platform: str = sys.platform,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    wall_now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
) -> bool:
    """Whether the system clock is confirmed in this boot (L9).

    A marker of this boot confirms it without asking systemd. Else on
    Linux only systemd's exact NTPSynchronized=yes counts; a missing
    timedatectl, a hang or any other output means unconfirmed. A yes
    with a known boot id writes the marker; if that fails, the clock is
    confirmed all the same and failed gets the error. macOS has no
    timedatectl, but a battery clock and network time of its own: its
    clock counts as confirmed.
    """
    if boot is not None:
        marker = read_marker(data_dir)
        if marker is not None and marker.boot_id == boot:
            return True
    if platform == "darwin":
        return True
    try:
        result = run(
            ["timedatectl", "show", "-p", "NTPSynchronized"],
            capture_output=True,
            text=True,
            timeout=TIMEDATECTL_TIMEOUT_S,
            check=False,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    if not (
        result.returncode == 0
        and result.stdout.strip() == "NTPSynchronized=yes"
    ):
        return False
    if boot is not None:
        try:
            write_marker(data_dir, boot, "ntp", wall_now())
        except OSError as error:
            failed(error)
    return True


def set_system_clock(unix_s: float) -> None:
    """Set the system clock to unix_s; raises OSError, EPERM without
    CAP_SYS_TIME."""
    # Not every platform has clock_settime, and a time beyond the
    # platform's time_t raises OverflowError: both are a refusal like
    # the kernel's.
    settime = getattr(time, "clock_settime", None)
    realtime = getattr(time, "CLOCK_REALTIME", None)
    if settime is None or realtime is None:
        raise OSError(errno.ENOTSUP, "no clock_settime on this platform")
    try:
        settime(realtime, unix_s)
    except OverflowError as error:
        raise OSError(errno.EINVAL, str(error)) from error
