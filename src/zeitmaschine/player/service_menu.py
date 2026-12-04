"""The service mode's menu and texts (E6, E8): data only, no logic.

The director walks this menu; the app names an action's outcome by its
entry's label.
"""

import enum
from dataclasses import dataclass

from zeitmaschine.core.events import Button
from zeitmaschine.player.view import ServicePage

# The key test closes after this long without a press (E6).
KEY_TEST_IDLE = 5.0
# How many of the last key names the key test keeps.
KEY_TEST_SHOWN = 5


class ServiceAction(enum.Enum):
    """What the service mode asks of the app (E6, E7, E8)."""

    AIM_START = enum.auto()
    AIM_STOP = enum.auto()
    HOTSPOT_TOGGLE = enum.auto()
    NEW_PASSWORD = enum.auto()
    NEW_LIVE_SCENE = enum.auto()
    REBOOT = enum.auto()
    SHUTDOWN = enum.auto()
    DESKTOP = enum.auto()


@dataclass(frozen=True)
class Entry:
    """A menu entry: a page it opens, or an action it asks question for."""

    label: str
    page: ServicePage | None = None
    action: ServiceAction | None = None
    question: str = ""


# The texts of the service mode (E6, E8), the menu in the spec's order.
MENU = (
    Entry("Kamera ausrichten", page=ServicePage.AIM),
    Entry("WLAN", page=ServicePage.WLAN),
    Entry(
        "Hotspot an/aus",
        action=ServiceAction.HOTSPOT_TOGGLE,
        question="Wirklich Hotspot umschalten?",
    ),
    Entry(
        "WLAN-Passwort neu",
        action=ServiceAction.NEW_PASSWORD,
        question="Wirklich neues WLAN-Passwort?",
    ),
    Entry("Tastentest", page=ServicePage.KEY_TEST),
    Entry(
        "Neue Live-Szene",
        action=ServiceAction.NEW_LIVE_SCENE,
        question="Wirklich neue Live-Szene starten?",
    ),
    Entry(
        "Pi neu starten",
        action=ServiceAction.REBOOT,
        question="Wirklich neu starten?",
    ),
    Entry(
        "Herunterfahren",
        action=ServiceAction.SHUTDOWN,
        question="Wirklich herunterfahren?",
    ),
    Entry(
        "Desktop",
        action=ServiceAction.DESKTOP,
        question="Wirklich zum Desktop wechseln?",
    ),
)
MENU_LABELS = tuple(entry.label for entry in MENU)
# The label of each action's entry, for its outcome line (E6).
ACTION_LABELS = {entry.action: entry.label for entry in MENU if entry.action}
# "Abbrechen" comes first and is preselected.
DIALOG_BUTTONS = ("Abbrechen", "Ja")
CANCEL, YES = 0, 1
# The names of spec section 3.
KEY_NAMES = {
    Button.BACK: "◀◀ Zurück",
    Button.PLAY: "▶/❚❚ Play/Pause",
    Button.FORWARD: "▶▶ Vor",
    Button.PREV: "|◀ Vorherige",
    Button.NEXT: "▶| Nächste",
}
