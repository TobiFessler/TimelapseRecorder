"""Position and speed within one scene (spec Z1-Z13, L2, L3).

Pure logic: every call takes the current time, nothing reads a clock.
"""

import enum
import math
from dataclasses import dataclass

from zeitmaschine.core.params import Params

# While riding, the position moves in steps of at most this many seconds, so
# a bound is flashed close to when it was hit, and a backward coast that
# turns forward under Play is not swallowed by the clamp at the start.
_MAX_STEP = 0.01


class Direction(enum.IntEnum):
    """Direction of a ride; the value is the sign of its speed."""

    BACKWARD = -1
    FORWARD = 1


@dataclass
class _Ride:
    direction: Direction
    # The ramp counts from the ride's first press, so rapid taps accelerate
    # like a hold (Z4, Z8).
    start_t: float
    # MIN_FAHRT counts from the latest press of the driving key (Z5, Z8),
    # also after it took over (Z6, Z11).
    press_t: float
    # Set when a tap let go of the key; the ride then runs out (Z5).
    release_t: float | None = None
    # The ride is pressing against a bound; a bump is flagged once per hit.
    pushing: bool = False


def _smoothstep(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return x * x * (3.0 - 2.0 * x)


def _checked_frame_count(frame_count: int) -> int:
    if frame_count < 1:
        raise ValueError(f"frame_count must be >= 1, got {frame_count}")
    return frame_count


class Transport:  # pylint: disable=too-many-instance-attributes
    """Position and speed within one scene.

    Starts at frame 0 with Play (S2). Every event first advances to its
    time t, then applies. A t earlier than the last one, or not finite,
    counts as no time passing. The first call with a finite t only sets
    the clock; a press before that is ignored, having no time to start at.
    """

    def __init__(self, frame_count: int, params: Params) -> None:
        self._params = params
        self._frame_count = _checked_frame_count(frame_count)
        self._position = 0.0
        self._playing = True
        self._t: float | None = None
        # Held directions with their press times, in press order; the last
        # one drives (Z10, Z11).
        self._held: dict[Direction, float] = {}
        self._ride: _Ride | None = None
        self._last_bump_t: float | None = None

    @property
    def position(self) -> float:
        """Frame index, with fraction, within [0, frame_count - 1]."""
        return self._position

    @property
    def frame(self) -> int:
        """Index of the frame to show."""
        return math.floor(self._position)

    @property
    def speed(self) -> float:
        """Commanded speed in frames per second; negative is backward."""
        if self._t is None:
            return self._base_speed()
        return self._speed_at(self._t)

    @property
    def playing(self) -> bool:
        """Base state: Play (True) or Pause (False)."""
        return self._playing

    @property
    def riding(self) -> bool:
        """A ride is in progress, including its minimum and its coast."""
        return self._ride is not None

    @property
    def at_start(self) -> bool:
        """The position is at the first frame."""
        return self._position <= 0.0

    @property
    def at_end(self) -> bool:
        """The position is at the last frame."""
        return self._position >= self._frame_count - 1

    @property
    def last_bump_t(self) -> float | None:
        """When a ride last hit a bound (Z12), or None."""
        return self._last_bump_t

    def press(self, direction: Direction, t: float) -> None:
        """A direction key went down."""
        t = self._advance(t)
        if t is None:
            return
        self._held.pop(direction, None)
        self._held[direction] = t
        ride = self._ride
        if ride is not None and ride.direction == direction:
            ride.press_t = t  # Z8
            ride.release_t = None
        else:  # Z3, Z10
            ride = self._ride = _Ride(direction, start_t=t, press_t=t)
        forward = direction == Direction.FORWARD
        at_bound = self.at_end if forward else self.at_start
        if at_bound:
            # Every press against the bound flashes, not only the first (S9).
            self._last_bump_t = t  # Z12
            ride.pushing = True

    def release(self, direction: Direction, t: float) -> None:
        """A direction key went up; ignored if it was not down."""
        t = self._advance(t)
        if direction not in self._held:
            return
        was_driving = direction == next(reversed(self._held))
        del self._held[direction]
        if not was_driving:
            return
        if self._held:
            # Z11: the ramp restarts, but a key held longer than MIN_FAHRT
            # still stops at once when let go (Z6).
            driving = next(reversed(self._held))
            self._ride = _Ride(driving, start_t=t, press_t=self._held[driving])
        elif t - self._ride.press_t > self._params.min_fahrt:
            self._ride = None  # Z6
        else:
            self._ride.release_t = t  # Z5: a tap runs out on its own

    def toggle_play(self, t: float) -> None:
        """Play/Pause went down: flip the base state, a ride goes on (Z9)."""
        self._advance(t)
        self._playing = not self._playing

    def update(self, t: float) -> None:
        """Advance to time t."""
        self._advance(t)

    def set_frame_count(self, frame_count: int) -> None:
        """Change the scene length; the position stays unless cut off (L2)."""
        self._frame_count = _checked_frame_count(frame_count)
        self._position = min(self._position, frame_count - 1.0)

    def _advance(self, t: float) -> float | None:
        """Move to time t; return the time an event at t applies at.

        None while the clock is not set.
        """
        if not math.isfinite(t):
            return self._t
        if self._t is None:
            self._t = t
        while t > self._t:
            end = t
            if self._ride is not None:
                end = min(end, self._t + _MAX_STEP, self._next_change())
            self._step(end)
        return self._t

    def _step(self, end: float) -> None:
        start = self._t
        # Between two phase changes the speed is a cubic polynomial in t,
        # which Simpson's rule integrates exactly. So the result does not
        # depend on how often update() is called.
        speeds = (
            self._speed_at(start)
            + 4.0 * self._speed_at((start + end) / 2.0)
            + self._speed_at(end)
        )
        target = self._position + (end - start) * speeds / 6.0
        self._position = min(max(target, 0.0), self._frame_count - 1.0)
        self._t = end
        ride = self._ride
        if ride is None:
            return
        pushing = self._position != target
        if pushing and not ride.pushing:
            self._last_bump_t = end  # Z12
        ride.pushing = pushing
        if ride.release_t is not None and end >= self._coast_end(ride):
            self._ride = None  # Z7

    def _next_change(self) -> float:
        """Next time after now at which the speed curve changes shape."""
        ride = self._ride
        changes = (
            ride.start_t + self._params.rampe,
            self._coast_start(ride),
            self._coast_end(ride),
        )
        return min((c for c in changes if c > self._t), default=math.inf)

    def _speed_at(self, t: float) -> float:
        base = self._base_speed()
        ride = self._ride
        if ride is None:
            return base
        if ride.release_t is None:
            return self._ride_speed(ride, t)
        # Z4 accelerates only while the key is held.
        top = self._ride_speed(ride, ride.release_t)
        coast_start = self._coast_start(ride)
        if t <= coast_start:
            return top
        # Z5: brake softly from the ride speed to the base speed.
        braking = _smoothstep((t - coast_start) / self._params.ausrollen)
        return top + (base - top) * braking

    def _ride_speed(self, ride: _Ride, t: float) -> float:
        """Z3, Z4: SPUL_START at the press, softly up to SPUL_MAX."""
        params = self._params
        top = params.spul_max(self._frame_count)
        ramp = _smoothstep((t - ride.start_t) / params.rampe)
        multiple = params.spul_start + (top - params.spul_start) * ramp
        return ride.direction * params.grund_fps * multiple

    def _base_speed(self) -> float:
        return float(self._params.grund_fps) if self._playing else 0.0

    def _coast_start(self, ride: _Ride) -> float:
        return ride.press_t + self._params.min_fahrt

    def _coast_end(self, ride: _Ride) -> float:
        return self._coast_start(ride) + self._params.ausrollen
