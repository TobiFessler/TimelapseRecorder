"""`/api/recording`: start, stop and retime the live scene from a phone.

A bad field is answered with FastAPI's 422: each item of `detail` names
the field in `loc` (`["body", "title"]`) and carries one German text in
`msg`, which the phone shows at that field.
"""

import asyncio
import errno
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import (
    BaseModel,
    Field,
    StringConstraints,
    ValidationError,
    ValidatorFunctionWrapHandler,
    WrapValidator,
)
from pydantic_core import PydanticCustomError

from zeitmaschine.scenes import (
    MAX_INTERVAL_S,
    MIN_INTERVAL_S,
    SceneError,
    new_scene,
    retime_live,
    stop_live,
)

logger = logging.getLogger(__name__)

TITLE_MAX = 80
NO_RECORDING = "Es läuft keine Aufnahme."


def _in_german(message: str) -> WrapValidator:
    """Any error of the field becomes message, whatever pydantic found."""

    def validate(value: Any, handler: ValidatorFunctionWrapHandler) -> Any:
        try:
            return handler(value)
        except ValidationError:
            raise PydanticCustomError("invalid", message) from None

    return WrapValidator(validate)


Title = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=TITLE_MAX
    ),
    _in_german(f"Der Titel muss 1 bis {TITLE_MAX} Zeichen lang sein."),
]
Interval = Annotated[
    float,
    Field(ge=MIN_INTERVAL_S, le=MAX_INTERVAL_S, allow_inf_nan=False),
    _in_german("Das Intervall muss zwischen 1 s und 24 h liegen."),
]


class NewRecording(BaseModel):
    """A scene to record from now on; the title is stored trimmed."""

    title: Title
    interval_s: Interval


class IntervalChange(BaseModel):
    """A new capture interval for the live scene."""

    interval_s: Interval


class Recording(BaseModel):
    """The scene a request started, stopped or changed."""

    id: str


router = APIRouter(prefix="/api")


@router.post("/recording")
async def start_recording(body: NewRecording, request: Request) -> Recording:
    """Start a new live scene; the one recording so far stops (L1)."""
    scene_id = await written(
        new_scene, _data_dir(request), body.title, body.interval_s
    )
    await request.app.state.hub.refresh_status()
    return Recording(id=scene_id)


@router.post("/recording/stop")
async def stop_recording(request: Request) -> Recording:
    """Stop the live scene; 409 if none is live."""
    scene_id = await written(stop_live, _data_dir(request))
    if scene_id is None:
        raise HTTPException(409, detail=NO_RECORDING)
    await request.app.state.hub.refresh_status()
    return Recording(id=scene_id)


@router.patch("/recording")
async def change_interval(body: IntervalChange, request: Request) -> Recording:
    """Change the live scene's capture interval; 409 if none is live."""
    scene_id = await written(retime_live, _data_dir(request), body.interval_s)
    if scene_id is None:
        raise HTTPException(409, detail=NO_RECORDING)
    await request.app.state.hub.refresh_status()
    return Recording(id=scene_id)


async def written[T](write: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """write(...) off the loop; a failed write becomes a German 500.

    Without it the phone gets a bare 500 and blames the connection, while
    the likely cause is the SD card.
    """
    try:
        return await asyncio.to_thread(write, *args, **kwargs)
    except (OSError, SceneError) as error:
        logger.exception("%s failed", write.__name__)
        raise HTTPException(
            500, detail=f"Speichern fehlgeschlagen: {_reason(error)}"
        ) from error


# The phone gets German only; the English strerror goes to the log.
_REASONS = {
    errno.ENOSPC: "kein Platz mehr auf der SD-Karte.",
    errno.EROFS: "die SD-Karte ist nur lesbar eingebunden.",
    errno.ENOENT: "die Szene ist nicht mehr da.",
    errno.EACCES: "keine Schreibrechte.",
    errno.EPERM: "keine Schreibrechte.",
}


def _reason(error: OSError | SceneError) -> str:
    if isinstance(error, SceneError):
        return "eine Szenendatei ist nicht lesbar."
    return _REASONS.get(
        error.errno or 0, "Ein-/Ausgabefehler. Ist die SD-Karte in Ordnung?"
    )


def _data_dir(request: Request) -> Path:
    return request.app.state.config.data_dir
