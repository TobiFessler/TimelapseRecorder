"""The trash: deleted scenes kept under scenes/.papierkorb/ until purged.

A scene is moved there with one rename on the same file system, so it is
either a scene or in the trash, never half of each. The trash folder's
dot keeps the catalog, the recorder and every other reader of scenes/
from seeing it: none of them needs to know about deleted scenes.

Moves in and out run under the meta lock, as does the live check before
a move, so the recorder's scene never goes into the trash (L1): only
new_scene() makes a scene live, and it takes the same lock.
"""

import json
import logging
import os
import shutil
import uuid
from collections.abc import Collection, Iterator
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from zeitmaschine.core.scenes.catalog import Scene
from zeitmaschine.core.scenes.edit import catalog_order, number_scenes
from zeitmaschine.core.scenes.format import (
    META_LOCK,
    SCENE_FILE,
    SCENES_DIR,
    TRASH_DIR,
    FrameEntry,
    SceneError,
    fsync_dir,
    lock_file,
    read_scene_meta,
    write_atomic,
    write_scene_meta,
)

logger = logging.getLogger(__name__)

# A purged scene is renamed to this first and then removed, so one cut
# short is out of the list at once and finished by the next purge.
_PURGING = ".weg-"
# In a trashed scene's folder, as JSON: "id", the scene's id; "trashed",
# the trashed scenes that stood right above it, nearest first; "after",
# the scenes above it in the list, nearest first, and null for the top;
# "before", the scene after it in the list, or null.
PLACE_FILE = ".papierkorb.json"
# _spot() without a place.
_NOWHERE = object()


class LiveScene(Exception):
    """The scene is live: the recorder writes into it."""


class NotFound(Exception):
    """No scene, or no trashed scene, of this id."""


@dataclass(frozen=True)
class _Place:
    """Where a trashed scene stood, from its PLACE_FILE."""

    id: str | None
    trashed: list[str]
    after: list[str | None]
    before: str | None


@dataclass(frozen=True)
class TrashedScene:  # pylint: disable=too-many-instance-attributes
    """A scene in the trash, as the trash list shows it.

    id: its folder name in the trash, usually the id it had as a scene;
    path: that folder.
    readable: scene.toml loads; else title is the id and frames are 0.
    size_bytes: what purging it frees, as allocated on disk.
    deleted_at: when it was moved to the trash, in seconds since the epoch.
    """

    id: str
    path: Path
    title: str
    readable: bool
    hidden: bool
    order: int | None
    frame_count: int
    first: FrameEntry | None
    last: FrameEntry | None
    size_bytes: int
    deleted_at: float


def trash_scene(data_dir: Path, scene_id: str) -> str:
    """Move a scene into the trash; returns its id there.

    Raises LiveScene for a scene flagged live, NotFound without the
    folder, SceneError if its scene.toml is unusable (the catalog lists no
    such scene). The id stays unless the trash already holds one by that
    name. Order and hidden stay in scene.toml; PLACE_FILE notes the id
    and the scenes it may follow, for a restore: first the trashed ones
    that stood right above it, then those above it in the list. The list
    is read under the lock, unlike edit.py's writers: a delete is rare,
    and a list read before it could miss a restore just made.
    """
    scenes_dir = data_dir / SCENES_DIR
    trash_dir = scenes_dir / TRASH_DIR
    with lock_file(data_dir / META_LOCK):
        listed = catalog_order(data_dir)
        scene_dir = _child(scenes_dir, scene_id)
        if scene_dir is None:
            raise NotFound(scene_id)
        if read_scene_meta(scene_dir / SCENE_FILE).live:
            raise LiveScene(scene_id)
        _write_place(scene_dir, _place_of(data_dir, scene_id, listed))
        name = _free_name(trash_dir, scene_id)
        try:
            trash_dir.mkdir(exist_ok=True)
            os.rename(scene_dir, trash_dir / name)
        except OSError:
            # Still a scene: it needs no place.
            (scene_dir / PLACE_FILE).unlink(missing_ok=True)
            raise
        # The folder's mtime says when it was deleted; no reader of
        # scenes looks at a scene folder's own mtime.
        os.utime(trash_dir / name)
        fsync_dir(trash_dir)
        fsync_dir(scenes_dir)
    logger.info("scene %s moved to the trash as %s", scene_id, name)
    return name


def restore_scene(data_dir: Path, trash_id: str) -> str:
    """Move a scene out of the trash; returns its id as a scene.

    Its old id if no scene took it meanwhile, else the next free one with
    -2, -3, … Back at its old place where it can be: right after the
    nearest scene listed of those PLACE_FILE names, the scenes numbered
    anew as a reorder numbers them. Without a PLACE_FILE at its old
    order, and a scene holding that number now moves down with every
    later one. Hidden stays as it was. A scene flagged live by hand in
    the trash comes back not live, so restoring never adds a second live
    one (L1). Raises
    NotFound without such a scene in the trash, SceneError if its
    scene.toml is unusable: the catalog would skip it (S10), so it would
    be in no list at all. The list is read under the lock, as in
    trash_scene(): two restores in a row each number the scenes they see.
    """
    scenes_dir = data_dir / SCENES_DIR
    trash_dir = scenes_dir / TRASH_DIR
    with lock_file(data_dir / META_LOCK):
        source = _child(trash_dir, trash_id)
        if source is None:
            raise NotFound(trash_id)
        meta = read_scene_meta(source / SCENE_FILE)
        if meta.live:
            meta = replace(meta, live=False, paused=False)
            write_scene_meta(source, meta)
        listed = catalog_order(data_dir)
        place = _read_place(source)
        old_id = place.id if place is not None and place.id else trash_id
        name = _free_name(scenes_dir, old_id)
        os.rename(source, scenes_dir / name)
        # Only now: a rename that fails leaves the place for the next try.
        _drop_place(scenes_dir / name)
        if name != old_id:
            _renamed_in_places(data_dir, old_id, name)
        fsync_dir(scenes_dir)
        fsync_dir(trash_dir)
        _place(data_dir, name, meta.order, place, listed)
    logger.info("scene %s restored from the trash as %s", trash_id, name)
    return name


def purge_scene(data_dir: Path, trash_id: str) -> None:
    """Remove a scene from the trash for good; raises NotFound without it.

    Blocks until its files are gone, which takes a while for a big scene
    on an SD card. Leftovers of a purge cut short go too.
    """
    trash_dir = data_dir / SCENES_DIR / TRASH_DIR
    with lock_file(data_dir / META_LOCK):
        source = _child(trash_dir, trash_id)
        if source is None:
            raise NotFound(trash_id)
        aside = _set_aside(trash_dir, source)
    logger.info("scene %s purged from the trash", trash_id)
    _remove_set_aside(trash_dir, {aside})


def empty_trash(data_dir: Path, ids: Collection[str]) -> list[str]:
    """Remove the scenes of these ids from the trash for good; returns
    those that were there.

    The ids the person confirmed: a scene deleted meanwhile, say on
    another phone, stays.
    """
    trash_dir = data_dir / SCENES_DIR / TRASH_DIR
    with lock_file(data_dir / META_LOCK):
        folders = [f for f in trashed(data_dir) if f.name in ids]
        aside = {_set_aside(trash_dir, folder) for folder in folders}
    names = [folder.name for folder in folders]
    if names:
        logger.info("trash emptied: %s", ", ".join(names))
    _remove_set_aside(trash_dir, aside)
    return names


def trashed(data_dir: Path) -> Iterator[Path]:
    """The folders in the trash, none without one."""
    trash_dir = data_dir / SCENES_DIR / TRASH_DIR
    try:
        entries = list(os.scandir(trash_dir))
    except FileNotFoundError:
        return
    for entry in sorted(entries, key=lambda e: e.name):
        if entry.is_dir(follow_symlinks=False) and not entry.name.startswith(
            "."
        ):
            yield Path(entry.path)


def describe(folder: Path) -> TrashedScene:
    """A trashed scene folder for the list; reads all of it, so it is slow
    for a big scene. Raises OSError if the folder cannot be read."""
    deleted_at = folder.stat().st_mtime
    try:
        scene = Scene(folder)
    except SceneError:
        scene = None
    frames = scene.frames if scene is not None else []
    meta = scene.meta if scene is not None else None
    return TrashedScene(
        id=folder.name,
        path=folder,
        title=meta.title if meta is not None else folder.name,
        readable=meta is not None,
        hidden=meta.hidden if meta is not None else False,
        order=meta.order if meta is not None else None,
        frame_count=len(frames),
        first=frames[0] if frames else None,
        last=frames[-1] if frames else None,
        size_bytes=disk_bytes(folder),
        deleted_at=deleted_at,
    )


def disk_bytes(folder: Path) -> int:
    """Bytes allocated on disk to the folder and all it holds."""
    total = 0
    stack = [folder]
    while stack:
        path = stack.pop()
        try:
            entries = list(os.scandir(path))
        except FileNotFoundError:
            continue
        for entry in entries:
            try:
                stat = entry.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            total += _allocated(stat)
            if entry.is_dir(follow_symlinks=False):
                stack.append(Path(entry.path))
    return total


def _allocated(stat: os.stat_result) -> int:
    blocks = getattr(stat, "st_blocks", None)
    return stat.st_size if blocks is None else blocks * 512


def _child(parent: Path, name: str) -> Path | None:
    """The folder parent/name if name is a plain folder name in it.

    Ids come from requests: no path is built from one that is not.
    """
    if not _plain(name):
        return None
    path = parent / name
    return path if path.is_dir() and not path.is_symlink() else None


def _plain(name: str) -> bool:
    """Whether name is a folder name no reader of scenes/ skips."""
    return bool(name) and not (
        name.startswith(".") or "/" in name or "\0" in name
    )


def _free_name(parent: Path, name: str) -> str:
    """name, or name-2, name-3, … whichever parent has no entry for."""
    candidate, number = name, 1
    while os.path.lexists(parent / candidate):
        number += 1
        candidate = f"{name}-{number}"
    return candidate


def _place_of(data_dir: Path, scene_id: str, listed: list[str]) -> _Place:
    """PLACE_FILE's content for a scene going to the trash.

    The trashed scenes that stood right above it, so scenes deleted one
    after another come back in their old order whichever is restored
    first: those that would come back right after the scene now above
    it, and right before this one or the one chained before. Then the
    scenes above it in the list; then the top.
    """
    if scene_id not in listed:
        return _Place(id=scene_id, trashed=[], after=[], before=None)
    index = listed.index(scene_id)
    above = listed[:index]
    neighbour = above[-1] if above else None
    places = _trashed_places(data_dir)
    in_trash = {place.id for _, place in places}
    chain: list[str] = []
    current = scene_id
    while True:
        found = next(
            (
                place.id
                for _, place in places
                if place.id
                and place.before == current
                and place.id != scene_id
                and place.id not in chain
                and _spot(place, listed, in_trash) == neighbour
            ),
            None,
        )
        if found is None:
            break
        chain.append(found)
        current = found
    return _Place(
        id=scene_id,
        trashed=chain,
        after=[*reversed(above), None],
        before=listed[index + 1] if index + 1 < len(listed) else None,
    )


def _trashed_places(data_dir: Path) -> list[tuple[float, _Place]]:
    """The place of each trashed scene that has one, with the time it was
    deleted, the one deleted last first: it was the nearest when it went.
    """
    places = []
    for folder in trashed(data_dir):
        place = _read_place(folder)
        try:
            deleted_at = folder.stat().st_mtime
        except OSError:
            continue
        if place is not None and place.id:
            places.append((deleted_at, place))
    places.sort(key=lambda item: item[0], reverse=True)
    return places


def _spot(place: _Place, listed: list[str], in_trash: set[str | None]):
    """The scene a restore would put this one right after: None for the
    top, _NOWHERE if PLACE_FILE names none listed.

    A trashed scene named counts once it is back: while the trash still
    holds one of that id, a listed scene of it is another, new one.
    """
    for slug in place.trashed:
        if slug in listed and slug not in in_trash:
            return slug
    for slug in place.after:
        if slug is None or slug in listed:
            return slug
    return _NOWHERE


def _write_place(scene_dir: Path, place: _Place) -> None:
    """Write PLACE_FILE into a trashed scene, or one going there.

    Best effort: without it a restore goes by the order alone.
    """
    try:
        write_atomic(scene_dir / PLACE_FILE, json.dumps(asdict(place)))
    except OSError as error:
        logger.warning("%s: place not noted: %s", scene_dir.name, error)


def _read_place(scene_dir: Path) -> _Place | None:
    """A trashed scene's PLACE_FILE; None without a usable one."""
    try:
        data = json.loads((scene_dir / PLACE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    old_id = data.get("id")
    chain = data.get("trashed")
    after = data.get("after")
    before = data.get("before")
    return _Place(
        id=old_id if isinstance(old_id, str) and _plain(old_id) else None,
        trashed=[
            slug
            for slug in (chain if isinstance(chain, list) else [])
            if isinstance(slug, str)
        ],
        after=[
            slug
            for slug in (after if isinstance(after, list) else [])
            if slug is None or isinstance(slug, str)
        ],
        before=before if isinstance(before, str) else None,
    )


def _renamed_in_places(data_dir: Path, old_id: str, name: str) -> None:
    """A scene came back as name, not as old_id: the trashed scenes that
    follow it name it so."""
    for folder in trashed(data_dir):
        place = _read_place(folder)
        if place is not None and old_id in place.trashed:
            chain = [name if slug == old_id else slug for slug in place.trashed]
            _write_place(folder, replace(place, trashed=chain))


def _drop_place(scene_dir: Path) -> None:
    """Remove PLACE_FILE from a restored scene: it holds no trace of the
    trash."""
    try:
        (scene_dir / PLACE_FILE).unlink(missing_ok=True)
    except OSError as error:
        logger.warning("%s: %s not removed: %s", scene_dir, PLACE_FILE, error)


def _place(
    data_dir: Path,
    name: str,
    order: int | None,
    place: _Place | None,
    listed: list[str],
) -> None:
    """Put a restored scene back in the order; hold the meta lock.

    Best effort, as _place_others() in edit.py is: a scene that cannot
    be read or written keeps its order, with a warning.
    """
    others = [slug for slug in listed if slug != name]
    if place is not None:
        in_trash = {p.id for _, p in _trashed_places(data_dir)}
        after = _spot(place, others, in_trash)
        if after is not _NOWHERE:
            others.insert(0 if after is None else others.index(after) + 1, name)
            try:
                number_scenes(data_dir, others)
            except (SceneError, OSError) as error:
                logger.warning("scenes not numbered after a restore: %s", error)
            return
    if order is not None:
        _make_room(data_dir / SCENES_DIR, order, name)


def _make_room(scenes_dir: Path, order: int, restored: str) -> None:
    """If a scene other than restored holds order, move it and every
    later one down by one.

    Hold the meta lock. The last first, so a crash midway leaves two
    scenes on one number at most, which the start time then sorts (L1).
    A scene that cannot be read or written keeps its order, with a
    warning: the restore goes on.
    """
    metas = {}
    for folder in scenes_dir.iterdir():
        if folder.name.startswith(".") or folder.name == restored:
            continue
        try:
            meta = read_scene_meta(folder / SCENE_FILE)
        except (SceneError, OSError):
            continue
        if meta.order is not None and meta.order >= order:
            metas[folder] = meta
    if all(meta.order != order for meta in metas.values()):
        return
    for folder, meta in sorted(
        metas.items(), key=lambda item: -(item[1].order or 0)
    ):
        try:
            write_scene_meta(folder, replace(meta, order=(meta.order or 0) + 1))
        except OSError as error:
            logger.warning("scene %s not moved down: %s", folder.name, error)


def _set_aside(trash_dir: Path, folder: Path) -> str:
    """Rename a trashed folder out of the list before it is removed;
    returns its new name."""
    name = f"{_PURGING}{uuid.uuid4().hex}"
    os.rename(folder, trash_dir / name)
    fsync_dir(trash_dir)
    return name


def sweep(data_dir: Path) -> None:
    """Finish purges cut short, e.g. by a power cut; logs what fails.

    For the web service's start: such leftovers take space no list shows.
    """
    try:
        _remove_set_aside(data_dir / SCENES_DIR / TRASH_DIR, set())
    except OSError as error:
        logger.warning("trash not swept: %s", error)


def _remove_set_aside(trash_dir: Path, mine: Collection[str]) -> None:
    """Remove every folder set aside for purging.

    Raises the first error with a folder of mine, the ones this purge set
    aside; one left over from before is only logged, so it does not fail
    every later purge. Without the lock: removing a big scene takes long,
    and nothing else touches these folders.
    """
    try:
        entries = [
            Path(e.path)
            for e in os.scandir(trash_dir)
            if e.name.startswith(_PURGING)
        ]
    except FileNotFoundError:
        return
    failed: OSError | None = None
    for path in entries:
        try:
            shutil.rmtree(path)
        except FileNotFoundError:
            continue  # another purge removed it meanwhile
        except OSError as error:
            logger.warning("%s not removed: %s", path, error)
            if path.name in mine:
                failed = failed or error
    if failed is not None:
        raise failed
