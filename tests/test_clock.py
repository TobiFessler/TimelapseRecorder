"""The clock's confirmation per boot (real time, step 2.2): L9."""

import errno
import json
import subprocess
import time
from datetime import datetime, timedelta, timezone

import pytest

from zeitmaschine.core import clock
from zeitmaschine.core.clock import (
    CLOCK_MARKER_FILE,
    ClockMarker,
    boot_id,
    clock_confirmed,
    read_marker,
    set_system_clock,
    write_marker,
)

NOW = datetime(2026, 7, 3, 14, 2, 11, tzinfo=timezone(timedelta(hours=2)))
YES = "NTPSynchronized=yes\n"


def run_timedatectl(stdout="", returncode=0, raises=None, calls=None):
    """A subprocess.run that answers like timedatectl, or raises."""

    def run(command, **_kwargs):
        if calls is not None:
            calls.append(command)
        if raises is not None:
            raise raises
        return subprocess.CompletedProcess(command, returncode, stdout, "")

    return run


def not_failed(error):
    """failed for checks that must not fail to write."""
    pytest.fail(f"marker write failed: {error}")


def test_boot_id_is_the_stripped_content_of_the_file(tmp_path):
    path = tmp_path / "boot_id"
    path.write_text("6f1c2e\n", encoding="utf-8")
    assert boot_id(path) == "6f1c2e"


def test_without_a_boot_id_file_there_is_no_boot_id(tmp_path):
    assert boot_id(tmp_path / "missing") is None


@pytest.mark.parametrize(
    "content",
    [
        None,  # missing
        "{",
        "[]",
        '"b1"',
        json.dumps({"boot_id": "b1", "source": "ntp"}),
        json.dumps({"boot_id": "", "source": "ntp", "wall": NOW.isoformat()}),
        json.dumps({"boot_id": 7, "source": "ntp", "wall": NOW.isoformat()}),
        json.dumps({"boot_id": "b1", "source": "gps", "wall": NOW.isoformat()}),
        json.dumps({"boot_id": "b1", "source": "ntp", "wall": "gestern"}),
        json.dumps({"boot_id": "b1", "source": "ntp", "wall": "2026-07-03"}),
    ],
)
def test_a_marker_that_is_missing_or_not_a_marker_reads_as_none(
    tmp_path, content
):
    if content is not None:
        (tmp_path / CLOCK_MARKER_FILE).write_text(content, encoding="utf-8")
    assert read_marker(tmp_path) is None


@pytest.mark.parametrize("source", ["ntp", "phone"])
def test_a_written_marker_reads_back(tmp_path, source):
    write_marker(tmp_path, "b1", source, NOW)
    assert read_marker(tmp_path) == ClockMarker("b1", source, NOW)


@pytest.mark.parametrize(
    ("marker", "boot", "answer", "confirmed", "asked", "after"),
    [
        # A marker of this boot holds, whatever systemd says now.
        ("b1", "b1", "NTPSynchronized=no\n", True, False, "b1"),
        # One of another boot is ignored ...
        ("b0", "b1", "NTPSynchronized=no\n", False, True, "b0"),
        # ... and replaced once network time confirms the clock.
        ("b0", "b1", YES, True, True, "b1"),
        (None, "b1", YES, True, True, "b1"),
        (None, "b1", "NTPSynchronized=no\n", False, True, None),
        # Without a boot id there is nothing to hold it for.
        (None, None, YES, True, True, None),
        ("b1", None, "NTPSynchronized=no\n", False, True, "b1"),
    ],
)
def test_l9_a_confirmation_holds_until_the_next_boot(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    tmp_path, marker, boot, answer, confirmed, asked, after
):
    if marker is not None:
        write_marker(tmp_path, marker, "phone", NOW - timedelta(hours=5))
    calls = []

    result = clock_confirmed(
        tmp_path,
        boot,
        failed=not_failed,
        platform="linux",
        run=run_timedatectl(answer, calls=calls),
        wall_now=lambda: NOW,
    )

    assert result is confirmed
    assert bool(calls) is asked
    written = read_marker(tmp_path)
    assert (written.boot_id if written else None) == after
    if after != marker:
        assert written == ClockMarker(boot, "ntp", NOW)


@pytest.mark.parametrize(
    ("platform", "run", "confirmed"),
    [
        ("linux", run_timedatectl(YES), True),
        ("linux", run_timedatectl("NTPSynchronized=no\n"), False),
        ("linux", run_timedatectl(YES, 1), False),
        ("linux", run_timedatectl("NTPSynchronized=yes, maybe\n"), False),
        ("linux", run_timedatectl(raises=FileNotFoundError()), False),
        (
            "linux",
            run_timedatectl(raises=subprocess.TimeoutExpired("timedatectl", 2)),
            False,
        ),
        ("darwin", run_timedatectl(raises=FileNotFoundError()), True),
    ],
)
def test_l9_only_systemds_exact_yes_confirms_the_clock_on_linux(
    tmp_path, platform, run, confirmed
):
    result = clock_confirmed(
        tmp_path, None, failed=not_failed, platform=platform, run=run
    )
    assert result is confirmed


def test_l9_a_marker_that_cannot_be_written_still_confirms_the_clock(
    tmp_path, monkeypatch
):
    def full_disk(_path, _text):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(clock, "write_atomic", full_disk)
    errors = []

    result = clock_confirmed(
        tmp_path,
        "b1",
        failed=errors.append,
        platform="linux",
        run=run_timedatectl(YES),
        wall_now=lambda: NOW,
    )

    assert result is True
    assert [error.errno for error in errors] == [errno.ENOSPC]


def _too_large_for_time_t(_clock_id, _unix_s):
    raise OverflowError("timestamp out of range for platform time_t")


@pytest.mark.parametrize(
    "settime, code",
    [(None, errno.ENOTSUP), (_too_large_for_time_t, errno.EINVAL)],
    ids=["no clock_settime", "beyond time_t"],
)
def test_a_clock_that_cannot_be_set_raises_oserror(monkeypatch, settime, code):
    """The web's set_clock catches OSError only."""
    if settime is None:
        monkeypatch.delattr(time, "clock_settime", raising=False)
    else:
        monkeypatch.setattr(time, "clock_settime", settime)

    with pytest.raises(OSError) as raised:
        set_system_clock(1_780_000_000.0)

    assert raised.value.errno == code


def test_the_clock_is_set_in_seconds_on_clock_realtime(monkeypatch):
    calls = []
    monkeypatch.setattr(time, "CLOCK_REALTIME", 0, raising=False)
    monkeypatch.setattr(
        time,
        "clock_settime",
        lambda clock_id, unix_s: calls.append((clock_id, unix_s)),
        raising=False,
    )

    set_system_clock(1_780_000_000.5)

    assert calls == [(time.CLOCK_REALTIME, 1_780_000_000.5)]
