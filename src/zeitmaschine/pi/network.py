"""The WLAN on the Pi (E8): what NetworkManager does, and the switches.

zm install sets up the hotspot profile, its password file and the units
that switch (deploy/zeitmaschine-wlan). The player, not root, only reads
with nmcli and starts those units; the password never reaches a command
line it runs, nor a log.
"""

import enum
import logging
import socket
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

# The hotspot profile's UUID, as zm writes it (HOTSPOT_UUID in zm).
HOTSPOT_UUID = "9c5aa21e-ac8e-4bfb-9294-cdab87a7563e"
# Readable by root and the installation's group only.
PASSWORD_FILE = Path("/etc/zeitmaschine/wlan-password")
# There while the hotspot runs because zeitmaschine-wlan boot started it,
# for this boot only, with the reason; a switch by hand removes it.
FALLBACK_FILE = Path("/run/zeitmaschine/wlan-auto")
DEVICE = "wlan0"
HOTSPOT_UNIT = "zeitmaschine-wlan@hotspot.service"
CLIENT_UNIT = "zeitmaschine-wlan@client.service"
PASSWORD_UNIT = "zeitmaschine-wlan@new-password.service"
# nmcli answers within a fraction of a second, also on a Pi 3; one that
# hangs must not hold the player's background thread, nor its heartbeat.
NMCLI_TIMEOUT_S = 2.0
# The player asks every 2 s. Each read starts nmcli twice, CPU the playback
# needs, while the WLAN rarely changes by itself; a switch reads at once.
CACHE_S = 10.0
# After a switch NetworkManager still joins a network and gets an address
# for some seconds: meanwhile the view follows at every ask.
SETTLING_S = 30.0
# A read that fails (nmcli timed out on a busy Pi) keeps the last known
# state this long, so the hotspot entry does not turn round for a moment.
KEEP_KNOWN_S = 3 * CACHE_S


class NetworkMode(enum.Enum):
    """The WLAN mode (E8), named as the service screen shows it."""

    HOTSPOT = "Hotspot"
    CLIENT = "Client"
    UNKNOWN = "unbekannt"


class Fallback(enum.Enum):
    """Why the hotspot came up by itself at boot, in client mode
    (zeitmaschine-wlan boot), worded as the screens show it."""

    NO_NETWORK = "kein bekanntes WLAN gefunden"
    NOT_CONNECTED = "WLAN nicht erreichbar"


# The reasons as zeitmaschine-wlan writes them into FALLBACK_FILE.
_FALLBACKS = {
    "no-network": Fallback.NO_NETWORK,
    "not-connected": Fallback.NOT_CONNECTED,
}


@dataclass(frozen=True)
class NetworkState:
    """What the WLAN does now (E8); None where it is not known.

    ssid is the hotspot's name or the network joined, address the Pi's
    IPv4 address in it, password the hotspot's, set in hotspot mode only.
    fallback is set while a hotspot runs that came up by itself at boot.
    """

    mode: NetworkMode = NetworkMode.UNKNOWN
    ssid: str | None = None
    address: str | None = None
    password: str | None = None
    fallback: Fallback | None = None


def read_state(password: bool = True) -> NetworkState:
    """What the WLAN does now; never raises, UNKNOWN when nmcli fails.

    Hotspot mode is the hotspot profile active on wlan0, client mode any
    other or none. The password and the fallback are read in hotspot mode
    only; the password not at all with password=False.
    """
    device = _nmcli(
        "-t", "-f", "GENERAL.CON-UUID,IP4.ADDRESS", "device", "show", DEVICE
    )
    if device is None:
        return NetworkState()
    fields = dict(
        line.split(":", 1) for line in device.splitlines() if ":" in line
    )
    if "GENERAL.CON-UUID" not in fields:
        logger.debug("nmcli device show said: %r", device)
        return NetworkState()
    uuid = fields["GENERAL.CON-UUID"]
    address = fields.get("IP4.ADDRESS[1]", "").split("/")[0] or None
    if uuid in ("", "--"):
        return NetworkState(NetworkMode.CLIENT, address=address)
    ssid = _nmcli(
        "-e",
        "no",
        "-g",
        "802-11-wireless.ssid",
        "connection",
        "show",
        "uuid",
        uuid,
    )
    if ssid is None:
        return NetworkState()
    ssid = ssid.rstrip("\n") or None
    if uuid != HOTSPOT_UUID:
        return NetworkState(NetworkMode.CLIENT, ssid, address)
    return NetworkState(
        NetworkMode.HOTSPOT,
        ssid,
        address,
        _read_password() if password else None,
        _read_fallback(),
    )


class Wlan:
    """The player's WLAN actions (E8), over a cached read_state().

    start_unit starts a systemd unit and says whether that worked. All
    methods run in the player's background threads; none raises.
    """

    def __init__(self, start_unit: Callable[[str], bool]) -> None:
        self._start_unit = start_unit
        self._state: NetworkState | None = None
        self._read_at = 0.0
        self._known_at = 0.0
        self._settling_until = 0.0

    def state(self) -> NetworkState:
        """The WLAN now, read at most every CACHE_S, or at every call for
        SETTLING_S after a switch."""
        now = time.monotonic()
        # A local copy: a switch in another thread may clear self._state.
        state = self._state
        cache_s = 0.0 if now < self._settling_until else CACHE_S
        if state is None or now - self._read_at >= cache_s:
            fresh = read_state()
            if fresh.mode is not NetworkMode.UNKNOWN:
                self._known_at = now
            elif (
                state is not None
                and state.mode is not NetworkMode.UNKNOWN
                and now - self._known_at < KEEP_KNOWN_S
            ):
                # Asked again after CACHE_S, like a good read.
                self._read_at = now
                return state
            if fresh != state:
                # Fields by name: the state's repr holds the password.
                logger.info(
                    "WLAN: %s, %s, %s%s",
                    fresh.mode.value,
                    fresh.ssid,
                    fresh.address,
                    (
                        f", automatisch: {fresh.fallback.value}"
                        if fresh.fallback
                        else ""
                    ),
                )
            self._state, self._read_at, state = fresh, now, fresh
        return state

    def set_hotspot(self, on: bool) -> bool:
        """Hotspot on, or off into client mode; whether it worked.

        Either way whatever the WLAN does now: zeitmaschine-wlan leaves a
        mode that is on already as it is.
        """
        unit = HOTSPOT_UNIT if on else CLIENT_UNIT
        return self._switched(self._start_unit(unit))

    def new_password(self) -> bool:
        """A new hotspot password; phones joined with the old one drop."""
        return self._switched(self._start_unit(PASSWORD_UNIT))

    def _switched(self, worked: bool) -> bool:
        self._settling_until = time.monotonic() + SETTLING_S
        self._state = None  # show the outcome at the next read
        return worked


def _nmcli(*args: str) -> str | None:
    """nmcli's output, None if it failed."""
    command = ["nmcli", *args]
    try:
        result = subprocess.run(
            command,
            timeout=NMCLI_TIMEOUT_S,
            capture_output=True,
            # An SSID may be any bytes.
            text=True,
            errors="replace",
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        logger.debug("%s failed: %s", " ".join(command), error)
        return None
    if result.returncode != 0:
        logger.debug(
            "%s failed with exit code %d: %s",
            " ".join(command),
            result.returncode,
            result.stderr.strip(),
        )
        return None
    return result.stdout


def _read_password() -> str | None:
    try:
        return PASSWORD_FILE.read_text(encoding="utf-8").strip() or None
    except (OSError, UnicodeDecodeError) as error:
        logger.debug("cannot read the hotspot password: %s", error)
        return None


def _read_fallback() -> Fallback | None:
    try:
        reason = FALLBACK_FILE.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        logger.debug("cannot read %s: %s", FALLBACK_FILE, error)
        return None
    return _FALLBACKS.get(reason)


def network_address() -> str | None:
    """The first non-loopback IPv4 address, None without one.

    Connecting a UDP socket only picks the route and source address;
    nothing is sent.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))  # TEST-NET-1, never reached
            address = probe.getsockname()[0]
    except OSError:
        return None
    if address.startswith("127.") or address == "0.0.0.0":
        return None
    return address


def local_name(host_name: str | None = None) -> str | None:
    """The name a phone opens the Pi by, in hotspot and client mode alike:
    the host name's first label and .local, in lower case.

    avahi-daemon publishes that name over mDNS on every interface, wlan0
    in hotspot mode too; the hotspot's DNS (deploy/zeitmaschine-wlan)
    also answers it for phones that ask by unicast DNS. host_name is
    socket.gethostname() unless given; None for an empty one or
    localhost, which no phone could open.
    """
    if host_name is None:
        host_name = socket.gethostname()
    label = host_name.split(".", 1)[0].strip().lower()
    if not label or label == "localhost":
        return None
    return f"{label}.local"
