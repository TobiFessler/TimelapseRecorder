"""Thumbnails of frames, scaled down while decoding and kept in memory.

libjpeg decodes at 1/8 … 1/1 of the size for a fraction of the work of a
full decode, so a thumbnail costs a few milliseconds per frame. Nothing is
written to disk, so the data dir stays the recorder's.
"""

import asyncio
from collections import OrderedDict
from pathlib import Path

import simplejpeg

# Well under the 32 MB the web process may spend on thumbnails.
CACHE_BYTES = 24 * 1024 * 1024
QUALITY = 80


def make_thumb(jpeg: bytes, width: int) -> bytes:
    """The JPEG decoded at the smallest scale at least width wide."""
    image = simplejpeg.decode_jpeg(jpeg, min_width=width, min_height=0)
    return simplejpeg.encode_jpeg(image, quality=QUALITY)


class Thumbs:  # pylint: disable=too-few-public-methods
    """The latest thumbnails, the least recently used dropped first.

    Used on the event loop only; decoding runs in a thread, one at a time,
    so a page full of thumbnails takes one core, not all of the player's.
    """

    def __init__(self, max_bytes: int = CACHE_BYTES) -> None:
        self.max_bytes = max_bytes
        self.cached_bytes = 0
        self._cache: OrderedDict[tuple[Path, int, int, int], bytes] = (
            OrderedDict()
        )
        self._decoding = asyncio.Semaphore(1)

    async def get(self, path: Path, width: int) -> bytes | None:
        """The frame's thumbnail; None if the file is missing or broken."""
        # A frame never changes once written (decision 14), but a scene
        # deleted by hand may come back under its slug with new frames at
        # the same paths; the file's identity tells them apart.
        try:
            stat = await asyncio.to_thread(path.stat)
        except OSError:
            return None
        key = (path, width, stat.st_ino, stat.st_mtime_ns)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        try:
            async with self._decoding:
                thumb = await asyncio.to_thread(_thumb_of_file, path, width)
        except (OSError, ValueError):
            return None
        # Another request may have made it meanwhile; counted once.
        if key not in self._cache:
            self._cache[key] = thumb
            self.cached_bytes += len(thumb)
        while self.cached_bytes > self.max_bytes:
            _, dropped = self._cache.popitem(last=False)
            self.cached_bytes -= len(dropped)
        return thumb


def _thumb_of_file(path: Path, width: int) -> bytes:
    return make_thumb(path.read_bytes(), width)
