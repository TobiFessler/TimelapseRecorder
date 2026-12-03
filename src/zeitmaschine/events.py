"""Button events as the input gate hands them to the director."""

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
