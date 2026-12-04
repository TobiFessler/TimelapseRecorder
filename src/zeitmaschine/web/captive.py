"""Captive-portal answers: a phone joining the Pi's hotspot opens the
interface in its sign-in sheet (decision 17).

When a phone joins a WLAN, its OS fetches a known probe URL and expects a
known "online" answer. The hotspot's DNS sends every name to the Pi, so
the probe lands here; a redirect instead of that answer makes the phone
show a sign-in sheet, and the redirect points it at the interface.

Only the known probe paths answer, in any case. The target is the address
the request arrived on, never the Host header, which names the probe's
host: nothing here may send the phone to another machine.

The target stays that address, not the Pi's .local name that the screens
show (pi.network.local_name): the sign-in sheet opens right after the
phone joins, and an IP address needs no name lookup that could still
fail there. People read and type the .local name; what a phone follows
by itself, this redirect and the QR code, uses the address.
"""

import ipaddress

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.routing import APIRoute
from starlette.routing import Match
from starlette.types import Scope

PROBE_PATHS = (
    # Android, Chrome
    "/generate_204",
    "/gen_204",
    # Apple
    "/hotspot-detect.html",
    "/library/test/success.html",
    # Windows
    "/connecttest.txt",
    "/ncsi.txt",
    "/redirect",
    # Firefox
    "/canonical.html",
    "/success.txt",
)


class _AnyCase(APIRoute):
    """A route whose lower-case path matches in any case: Apple's probes
    vary it."""

    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        # Only for matching; the request keeps its path.
        return super().matches({**scope, "path": scope["path"].lower()})


async def redirect_to_interface(request: Request) -> Response:
    """302 to the interface at the address the request arrived on."""
    return interface_redirect(request.scope.get("server"))


def is_probe(path: str) -> bool:
    """path is one of the probe paths, in any case."""
    return path.lower() in PROBE_PATHS


def interface_redirect(server: tuple[str, int] | None) -> Response:
    """302 to the interface at ASGI's server address; 404 without one."""
    address = local_address(server)
    if address is None:
        return JSONResponse({"detail": "Not Found"}, 404)
    return RedirectResponse(
        f"http://{address}/",
        status_code=302,
        # The phone must probe again on its next join, not reuse this.
        headers={"Cache-Control": "no-store"},
    )


def local_address(server: tuple[str, int] | None) -> str | None:
    """host[:port] for a URL, from ASGI's server; None if not an IP.

    None too for a link-local address or one with a zone id: a URL cannot
    carry the zone, and without it the address names no single machine.
    """
    if server is None:
        return None
    host, port = server
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address):
        if address.scope_id is not None:
            return None
        if address.ipv4_mapped:
            address = address.ipv4_mapped
    if address.is_link_local:
        return None
    text = f"[{address}]" if address.version == 6 else str(address)
    return text if port == 80 else f"{text}:{port}"


router = APIRouter(route_class=_AnyCase)
for _path in PROBE_PATHS:
    router.add_api_route(
        _path,
        redirect_to_interface,
        methods=["GET", "HEAD"],
        # Not part of the API: openapi.json and the client stay unchanged.
        include_in_schema=False,
    )
