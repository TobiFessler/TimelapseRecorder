"""What the display shows, as plain data, and the German texts on it.

The renderer draws a View as it is: every decision about what is visible,
and every text, is made here or in the director.
"""

import enum
import math
from dataclasses import dataclass
from datetime import datetime

from zeitmaschine.core.events import Button
from zeitmaschine.player.transport import Direction, Rewind

TITLE = "ZEITMASCHINE"
NOW_LABEL = "JETZT"

_DAY_S = 86400
_HOUR_S = 3600

# Spans below the bound are told in the unit: (bound in seconds, unit in
# seconds, singular, plural, dative plural).
_UNITS = (
    (2 * 60, 1, "Sekunde", "Sekunden", "Sekunden"),
    (2 * _HOUR_S, 60, "Minute", "Minuten", "Minuten"),
    (2 * _DAY_S, _HOUR_S, "Stunde", "Stunden", "Stunden"),
    (math.inf, _DAY_S, "Tag", "Tage", "Tagen"),
)


class Symbol(enum.Enum):
    """State symbol of the overlay (O3)."""

    BACK = enum.auto()
    FORWARD = enum.auto()
    PLAY = enum.auto()
    PAUSE = enum.auto()


@dataclass(frozen=True)
class PreviewCard:
    """Title card over the dimmed first frame of a scene (S6).

    live_dot: show the red dot after the live duration line (O8), in its
    blink.
    """

    alpha: float
    position_text: str
    title: str
    description: str | None
    duration_text: str | None
    live_dot: bool = False


@dataclass(frozen=True)
class TimePart:
    """One part of the time label (O6, O10), e.g. `Tag 03` or `14:32`."""

    text: str
    alpha: float


TIME_SEPARATOR = " · "


@dataclass(frozen=True)
class Overlay:  # pylint: disable=too-many-instance-attributes
    """Overlay elements over the playing scene (O2-O5, O10).

    alpha: the fade after a press, of the band and every element shown on
    a press (O2). band: whether the band behind the bottom row shows, only
    when an element is shown on a press. The *_alpha fields are each
    element's own, from its setting: 1 always, alpha on a press, 0 never.
    progress runs from 0 to 1 over the scene, None without a progress bar.
    time_parts: the time label, right-aligned, parts joined by
    TIME_SEPARATOR. title: the scene's title at the top, None without.
    """

    alpha: float
    symbol: Symbol
    progress: float | None
    symbol_alpha: float = 0.0
    progress_alpha: float = 0.0
    time_parts: tuple[TimePart, ...] = ()
    title: str | None = None
    title_alpha: float = 0.0
    band: bool = True

    @property
    def time_label(self) -> str | None:
        """The whole time label as text, None without one."""
        if not self.time_parts:
            return None
        return TIME_SEPARATOR.join(part.text for part in self.time_parts)


@dataclass(frozen=True)
class Edge:
    """The glow at the edge a ride pushes against (O9).

    side FORWARD is the right edge (the end), BACKWARD the left (the
    start); strength runs from 0 to 1.
    """

    side: Direction
    strength: float


class ServicePage(enum.Enum):
    """A view of the service menu; it replaces the menu until it closes."""

    AIM = enum.auto()
    WLAN = enum.auto()
    KEY_TEST = enum.auto()


@dataclass(frozen=True)
class ServiceDialog:
    """Confirmation of a service action (E6).

    selected is the index of the highlighted button in buttons.
    """

    question: str
    buttons: tuple[str, ...]
    selected: int


@dataclass(frozen=True)
class LegendItem:
    """One part of the service screen's legend (E6): what the buttons do
    now, shown as their symbols, then text. No buttons: text only."""

    buttons: tuple[Button, ...]
    text: str


@dataclass(frozen=True)
class ServiceView:
    """Service screen (E6).

    lines: the status at the top.
    entries: the menu; selected is the index of the highlighted entry.
    dialog: a confirmation over the menu, or None.
    page: a view in place of the menu, or None.
    keys: names of the last keys pressed in the key test, newest last.
    legend: what the buttons do now, at the bottom.
    """

    lines: tuple[str, ...]
    entries: tuple[str, ...] = ()
    selected: int = 0
    dialog: ServiceDialog | None = None
    page: ServicePage | None = None
    keys: tuple[str, ...] = ()
    legend: tuple[LegendItem, ...] = ()


@dataclass(frozen=True)
class View:  # pylint: disable=too-many-instance-attributes
    """One frame of the display.

    empty: no playable scene; show TITLE on black (S10).
    service: when set, the service screen replaces everything else.
    service_opening: progress of the hold that opens the service mode,
    0..1, shown over everything else; None while nothing is shown (E6).
    service_holding: that hold is on, whether its ring shows or is turned
    off, so the status for the service mode is read before it opens.
    dim: how much to darken the frame, 0..1, under the preview card.
    speed: signed frames per second, for prefetching only.
    paused: keep the overlay's pause symbol visible, also once the overlay
    has faded out (O4).
    live_dot: show the red dot of the live picture (O8), in its blink.
    edge: the glow at a bound a ride pushes against (O9), or None.
    rewind: the rewind that follows the hold at the end or is in progress
    (Z16), for prefetching only.
    """

    scene_id: str | None = None
    frame: int = 0
    speed: float = 0.0
    dim: float = 0.0
    preview: PreviewCard | None = None
    overlay: Overlay | None = None
    paused: bool = False
    live_dot: bool = False
    edge: Edge | None = None
    rewind: Rewind | None = None
    service: ServiceView | None = None
    service_opening: float | None = None
    service_holding: bool = False
    empty: bool = False


def position_text(number: int, total: int) -> str:
    """Place of a scene in the collection, e.g. `ZEITMASCHINE — 03 / 12`."""
    return f"{TITLE} — {number:02d} / {total:02d}"


def duration_text(real_s: float, runtime_s: float) -> str:
    """Recorded time against running time, e.g. `7 Tage in 45 Sekunden`."""
    return f"{_span(real_s)} in {_span(runtime_s)}"


def live_text(real_s: float) -> str:
    """Duration line of a live scene (L5), e.g. `seit 3 Tagen · live`."""
    return f"seit {_span(real_s, dative=True)} · live"


def ago_text(seconds: float) -> str:
    """How long ago, e.g. `vor 3 Minuten`."""
    return f"vor {_span(seconds, dative=True)}"


def time_label(elapsed_s: float, wall: datetime | None) -> str:
    """Real time at a frame (O6), e.g. `Tag 03 · 14:32` or `Tag 03 · 14 h`.

    wall is the frame's confirmed local time (L9); without it the label
    counts hours since the start of the recording day.
    """
    return f"{day_text(elapsed_s)}{TIME_SEPARATOR}{clock_text(elapsed_s, wall)}"


def day_text(elapsed_s: float) -> str:
    """The day of the recording at a frame (O6), e.g. `Tag 03`."""
    return f"Tag {math.floor(elapsed_s / _DAY_S) + 1:02d}"


def clock_text(
    elapsed_s: float,
    wall: datetime | None,
    minutes: bool = True,
    by_day: bool = True,
) -> str:
    """The time at a frame (O6, O10), e.g. `14:32` or `14 h`.

    wall is the confirmed time of day. Without it the time counts from the
    start of the recording day, or with by_day False from the start of the
    recording, past 24 h.
    """
    if wall is not None:
        return f"{wall:%H:%M}" if minutes else f"{wall:%H} h"
    span = elapsed_s % _DAY_S if by_day else elapsed_s
    hours, mins = divmod(math.floor(span / 60), 60)
    # Two digits, so the label keeps its width while scrubbing.
    return f"{hours:02d}:{mins:02d}" if minutes else f"{hours:02d} h"


def scene_count_line(total: int, playable: int) -> str:
    """Scene count for the service screen (E6)."""
    if playable == total:
        return f"Szenen: {total}"
    return f"Szenen: {total} ({playable} mit Bildern)"


def _span(seconds: float, dative: bool = False) -> str:
    _, unit, singular, plural, dative_plural = next(
        (row for row in _UNITS if seconds < row[0]), _UNITS[-1]
    )
    # Round half up; a span is never told as zero.
    count = max(1, math.floor(seconds / unit + 0.5))
    if count == 1:
        return f"1 {singular}"
    return f"{count} {dative_plural if dative else plural}"
