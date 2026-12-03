"""What the player and the watcher ask of the Pi: desktop, player, power,
WLAN.

Plain functions over systemctl. The polkit rule `zm install` writes lets
the installation's user run exactly these (spec E6, E7), and start the
WLAN units (E8, network.py). A failure is logged, never raised: the caller
can only go on as before.
"""

import functools
import logging
import subprocess

from zeitmaschine.app import Actions
from zeitmaschine.network import Wlan

logger = logging.getLogger(__name__)

DESKTOP_UNIT = "zeitmaschine-desktop.service"
FESTIVAL_UNIT = "zeitmaschine-festival.service"
# Starting a oneshot unit only queues the switch; it returns at once.
_TIMEOUT_S = 30.0


def start_desktop() -> bool:
    """The desktop until the next boot; systemd stops the player (E7)."""
    return _systemctl("start", DESKTOP_UNIT)


def start_festival() -> bool:
    """The player until the next boot; systemd stops the desktop (E7)."""
    return _systemctl("start", FESTIVAL_UNIT)


def power_off() -> bool:
    """Shut the Pi down (E6)."""
    return _systemctl("poweroff")


def reboot() -> bool:
    """Restart the Pi (E6)."""
    return _systemctl("reboot")


def linux_actions() -> Actions:
    """The player's actions on the Pi."""
    wlan = Wlan(start_unit=functools.partial(_systemctl, "start"))
    return Actions(
        switch_to_desktop=start_desktop,
        shutdown=power_off,
        reboot=reboot,
        toggle_hotspot=wlan.toggle_hotspot,
        new_wlan_password=wlan.new_password,
        network_state=wlan.state,
    )


def _systemctl(*args: str) -> bool:
    # Never wait for a password nobody is there to type.
    command = ["systemctl", "--no-ask-password", *args]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=_TIMEOUT_S,
        )
    except (OSError, subprocess.SubprocessError) as error:
        logger.error("%s failed: %s", " ".join(command), error)
        return False
    if result.returncode != 0:
        logger.error(
            "%s failed with exit code %d: %s",
            " ".join(command),
            result.returncode,
            result.stderr.strip(),
        )
        return False
    logger.info("%s", " ".join(command))
    return True
