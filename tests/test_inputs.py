"""Keyboard input source on pygame's event queue (step 2.4): E2, E7."""

import pygame
import pytest

from zeitmaschine.core.events import Button, RawEvent
from zeitmaschine.inputs.keyboard import KeyboardSource


@pytest.fixture(name="post")
def fixture_post():
    """Posts pygame events to an empty queue; quits SDL afterwards."""
    pygame.display.init()
    window = pygame.Window("test", size=(10, 10))
    pygame.event.get()

    def post(kind, **attributes):
        pygame.event.post(pygame.event.Event(kind, **attributes))

    yield post
    window.destroy()
    pygame.quit()


def keyboard():
    """A source with D for Forward."""
    return KeyboardSource({pygame.K_d: Button.FORWARD})


def test_e2_mapped_keys_become_raw_edges_and_other_keys_are_ignored(post):
    source = keyboard()
    post(pygame.KEYDOWN, key=pygame.K_d)
    post(pygame.KEYDOWN, key=pygame.K_x)
    post(pygame.KEYUP, key=pygame.K_d)
    post(pygame.MOUSEMOTION, pos=(1, 1))

    events = source.poll(5.0)

    assert events == [
        RawEvent(Button.FORWARD, True, False, 5.0),
        RawEvent(Button.FORWARD, False, False, 5.0),
    ]
    assert not (source.desktop_requested or source.quit_requested)


@pytest.mark.parametrize(
    ("kind", "attributes", "desktop", "quit_"),
    [
        pytest.param(
            pygame.KEYDOWN, {"key": pygame.K_ESCAPE}, True, False, id="e7-esc"
        ),
        pytest.param(pygame.QUIT, {}, False, True, id="window-closed"),
    ],
)
def test_e7_escape_requests_the_desktop_and_closing_the_window_quits(
    post, kind, attributes, desktop, quit_
):
    source = keyboard()
    post(kind, **attributes)

    assert not source.poll(1.0)
    assert (source.desktop_requested, source.quit_requested) == (desktop, quit_)
