"""Raw key events from the input sources and clean button events."""

import enum
from dataclasses import dataclass


class Button(enum.Enum):
    """The five arcade buttons of spec section 3."""

    BACK = enum.auto()
    PLAY = enum.auto()
    FORWARD = enum.auto()
    PREV = enum.auto()
    NEXT = enum.auto()


@dataclass(frozen=True)
class ButtonEvent:
    """A button went down (pressed) or up at time t, in seconds."""

    button: Button
    pressed: bool
    t: float


@dataclass(frozen=True)
class RawEvent:
    """A key edge as an input source reports it, mapped to its button.

    repeat marks the OS's key repeats while a key is held (E2).
    """

    button: Button
    pressed: bool
    repeat: bool
    t: float
