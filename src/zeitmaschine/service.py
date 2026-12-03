"""What the service mode shows besides the menu, prepared off the render loop.

The camera picture for aiming, the WLAN view with its QR codes, the title
of a new live scene, and their German texts (E6, E8). The player's
background thread makes these; the renderer only draws them.
"""

import enum
import logging
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import segno

from zeitmaschine.director import KEY_TEST_IDLE
from zeitmaschine.frames import Decoder, Frame
from zeitmaschine.scenes import (
    PREVIEW_FILE,
    PREVIEW_REQUEST_FILE,
    SCENE_FILE,
    SCENES_DIR,
    SceneError,
    read_scene_meta,
)
from zeitmaschine.view import ago_text

logger = logging.getLogger(__name__)

# Shown for a value that cannot be read.
UNKNOWN = "—"

OPENING_TEXT = "Servicemodus – weiter halten"
KEY_TEST_TITLE = "Tastentest"
KEY_TEST_HINT = f"Schließt nach {KEY_TEST_IDLE:g} s ohne Tastendruck"
KEY_TEST_EMPTY = "Eine Taste drücken"

# A preview older than this is marked stale, as on the web camera page.
PREVIEW_STALE_S = 5.0
# Scanners want four light modules around a QR code.
QR_QUIET_ZONE = 4

# The status lines the WLAN view drops first where its QR codes need the
# room (E8), by how they start: the WLAN line its own lines repeat, the
# recorder's second free space figure, then what matters least while
# setting up the network. The camera lines (E6 always shows them) and the
# last action, often the hotspot just switched, go last.
WLAN_VIEW_DROPS = (
    "WLAN:",
    "Frei laut Recorder:",
    "Live-Szene:",
    "Version",
    "Verlorene Frames:",
    "Szenen:",
    "Frei:",
    "Uhrzeit:",
    "Recorder:",
    "Letzter Fehler:",
    "Letzte Aufnahme:",
    "Letzte Aktion:",
)

# [0-9], not \d: other scripts' digits are no running number.
_LIVE_NUMBER = re.compile(r"Live ([0-9]+)")


class NetworkMode(enum.Enum):
    """The WLAN mode (E8), named as the service screen shows it."""

    HOTSPOT = "Hotspot"
    CLIENT = "Client"
    UNKNOWN = "unbekannt"


@dataclass(frozen=True)
class NetworkState:
    """What the WLAN does now (E8); None where it is not known.

    ssid is the hotspot's name or the network joined, address the Pi's
    IPv4 address in it, password the hotspot's, set in hotspot mode only.
    """

    mode: NetworkMode = NetworkMode.UNKNOWN
    ssid: str | None = None
    address: str | None = None
    password: str | None = None


@dataclass(frozen=True)
class QrCode:
    """A QR code with its caption; modules is True where it is dark, quiet
    zone included."""

    caption: str
    payload: str
    modules: np.ndarray


@dataclass(frozen=True)
class WlanPage:
    """The WLAN view (E8): text lines and the QR codes below them."""

    lines: tuple[str, ...]
    codes: tuple[QrCode, ...]


@dataclass(frozen=True)
class AimPicture:
    """The Kamera ausrichten view (E6): the newest preview, if any, and a
    line on its age or why there is none; stale marks an old picture."""

    frame: Frame | None
    text: str
    stale: bool


def network_line(state: NetworkState) -> str:
    """The WLAN entry of the status line (E6)."""
    name = f" „{state.ssid}“" if state.ssid else ""
    return f"WLAN: {state.mode.value}{name}, {state.address or UNKNOWN}"


def wifi_payload(ssid: str, password: str) -> str:
    """The de-facto standard text phones read to join a WPA network."""
    return f"WIFI:T:WPA;S:{_wifi_escape(ssid)};P:{_wifi_escape(password)};;"


def _wifi_escape(text: str) -> str:
    # segno's own helper leaves the comma alone, which some readers split on.
    return "".join(f"\\{char}" if char in '\\;,":' else char for char in text)


def web_url(address: str) -> str:
    """The web interface's URL (docs/web-contract.md)."""
    return f"http://{address}/"


def qr_code(caption: str, payload: str) -> QrCode:
    """Encode payload; error level M survives a smudged screen."""
    matrix = np.array(segno.make_qr(payload, error="m").matrix, dtype=bool)
    return QrCode(caption, payload, np.pad(matrix, QR_QUIET_ZONE))


def wlan_page(state: NetworkState) -> WlanPage:
    """E8: mode, network name, address; in hotspot mode also the password
    and two QR codes, to join the WLAN and to open the web interface."""
    url = web_url(state.address) if state.address else None
    lines = [
        f"Modus: {state.mode.value}",
        f"Netzname: {state.ssid or UNKNOWN}",
    ]
    codes = []
    if state.mode is NetworkMode.HOTSPOT:
        lines.append(f"Passwort: {state.password or UNKNOWN}")
        if state.ssid and state.password:
            payload = wifi_payload(state.ssid, state.password)
            codes.append(qr_code("WLAN verbinden", payload))
        if url:
            codes.append(qr_code("Webinterface öffnen", url))
    lines.append(f"Adresse: {url or UNKNOWN}")
    return WlanPage(tuple(lines), tuple(codes))


def live_title(confirmed: bool, today: date, titles: Iterable[str]) -> str:
    """E6: "Live" and the date if the clock is confirmed, else "Live" and
    one more than the highest number of a "Live N" scene, from 1."""
    if confirmed:
        return f"Live {today:%d.%m.%Y}"
    numbers = [
        int(match[1])
        for title in titles
        if (match := _LIVE_NUMBER.fullmatch(title))
    ]
    return f"Live {max(numbers, default=0) + 1}"


def scene_titles(data_dir: Path) -> list[str]:
    """The titles of all scenes on disk, hidden ones included; not of
    dot folders, which are no scenes (new_scene skips them too)."""
    titles = []
    for path in sorted((data_dir / SCENES_DIR).glob(f"*/{SCENE_FILE}")):
        if path.parent.name.startswith("."):
            continue
        try:
            titles.append(read_scene_meta(path).title)
        except SceneError:
            continue
    return titles


def aim_text(age_s: float | None, waited_s: float) -> str:
    """The line under the camera picture (E6).

    age_s is the picture's age, None without one; waited_s how long the
    view has asked for pictures. Only after PREVIEW_STALE_S of asking is
    the recorder said not to answer, so an old picture from an earlier
    request does not raise a false alarm at the start.
    """
    stale = age_s is None or age_s > PREVIEW_STALE_S
    if not stale:
        return f"Kamerabild {ago_text(age_s)}"
    reason = (
        "der Recorder antwortet nicht"
        if waited_s > PREVIEW_STALE_S
        else "warte auf den Recorder"
    )
    if age_s is None:
        return f"Kein Kamerabild – {reason}"
    return f"Veraltet: Bild {ago_text(age_s)} – {reason}"


class Aim:  # pylint: disable=too-many-instance-attributes
    """The player's side of the camera preview (E6 Kamera ausrichten).

    Between start() and stop(), update() asks the recorder for pictures by
    touching the request file and decodes preview.jpg when it changed.
    Other requesters (the web camera page) touch the same file. All of it
    runs in the background thread.

    Ages and waits are taken on the monotonic clock: the system clock the
    recorder stamps files with may jump (network time, no battery clock).
    Only the first picture after start() is aged by it, as nothing else
    tells how old it is. Both clocks are injected for tests.
    """

    def __init__(
        self,
        data_dir: Path,
        decode: Decoder,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self._data_dir = data_dir
        self._decode = decode
        self._clock = clock
        self._wall_clock = wall_clock
        # When the view opened; None while it is closed.
        self._since: float | None = None
        self._mtime: float | None = None
        self._frame: Frame | None = None
        # When the picture shown was new, on the monotonic clock.
        self._new_at = 0.0
        # The last problem logged, so a repeat each second is not.
        self._error = ""

    def start(self) -> None:
        """The view opened."""
        self._since = self._clock()
        self._mtime, self._frame = None, None

    def stop(self) -> None:
        """The view closed; the request then lapses within 10 s."""
        self._since = None
        self._mtime, self._frame = None, None

    def update(self) -> AimPicture | None:
        """Keep the request fresh and load a new picture; None when
        closed."""
        if self._since is None:
            return None
        now = self._clock()
        try:
            # The recorder serves a request younger than 10 s; the
            # background thread comes by about once a second.
            (self._data_dir / PREVIEW_REQUEST_FILE).touch()
            preview = self._data_dir / PREVIEW_FILE
            mtime = preview.stat().st_mtime
            if mtime != self._mtime:
                pixels, scale = self._decode(preview.read_bytes())
                height, width = pixels.shape[:2]
                # Any change of the mtime, back or ahead, is a new picture.
                self._new_at = now
                if self._frame is None:
                    self._new_at -= max(0.0, self._wall_clock() - mtime)
                self._frame = Frame(
                    "preview", 0, width, height, pixels, pixels.nbytes, scale
                )
                self._mtime = mtime
            self._error = ""
        except FileNotFoundError:
            pass  # no picture yet
        except (OSError, ValueError) as error:
            if str(error) != self._error:
                logger.warning("camera preview: %s", error)
            self._error = str(error)
        age = None if self._frame is None else now - self._new_at
        stale = age is not None and age > PREVIEW_STALE_S
        return AimPicture(self._frame, aim_text(age, now - self._since), stale)
