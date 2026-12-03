"""Input sources: key edges from a device, mapped to the five buttons.

A source has poll(now) for the raw events since the last call, and two
flags that stay set once raised: desktop_requested (Esc, E7) and
quit_requested (the window was closed). initially_down() names the
buttons already held at start, which the gate ignores until released (E4).
"""

from collections.abc import Mapping

import pygame

from zeitmaschine.events import Button, RawEvent


class KeyboardSource:
    """Keys from pygame's event queue; call after the window exists.

    pygame's key repeat stays off, so every event is a real edge.
    """

    def __init__(self, keys: Mapping[int, Button]) -> None:
        self._keys = dict(keys)
        self.desktop_requested = False
        self.quit_requested = False

    def initially_down(self) -> set[Button]:
        """The mapped buttons whose keys are down now."""
        # The key state only follows processed events; pump keeps them
        # queued for poll.
        pygame.event.pump()
        pressed = pygame.key.get_pressed()
        return {button for code, button in self._keys.items() if pressed[code]}

    def poll(self, now: float) -> list[RawEvent]:
        """The key edges since the last call, all stamped with now."""
        events = []
        # Drains the whole queue, so window events do not pile up.
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.quit_requested = True
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                self.desktop_requested = True
            elif event.type in (pygame.KEYDOWN, pygame.KEYUP):
                button = self._keys.get(event.key)
                if button is not None:
                    pressed = event.type == pygame.KEYDOWN
                    events.append(RawEvent(button, pressed, False, now))
        return events
