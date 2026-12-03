"""Renderer: draws a View and a frame on the GPU, with vsync.

Everything visible, every alpha and every text comes from the View; this
module only draws it. Layout is in logical (visitor-facing) coordinates on
a render-target texture, which is copied rotated onto the physical screen.
"""

import logging
import math
import textwrap
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pygame
from pygame._sdl2 import video

from zeitmaschine.frames import Frame
from zeitmaschine.scenes import Crop
from zeitmaschine.view import (
    TITLE,
    Overlay,
    PreviewCard,
    ServiceView,
    Symbol,
    View,
)

logger = logging.getLogger(__name__)

FONT_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"

BLACK = (0, 0, 0)
OFF_WHITE = (237, 232, 223)
AMBER = (255, 176, 0)

# Text sizes as fractions of the logical height, readable from a few metres.
_TITLE_SIZE = 0.05
_DESCRIPTION_SIZE = 0.024
_SMALL_SIZE = 0.02
_TIME_SIZE = 0.028
_MIN_FONT_PX = 8
# Titles and descriptions may be long; they wrap, centred, within the margins.
_WRAPPED_STYLES = ("title", "description")

_MARGIN = 0.06  # of the logical width
_BAND_HEIGHT = 0.18  # overlay backdrop, of the logical height
_BAND_DARKNESS = 0.75
_BAR_HEIGHT = 0.005
_BAR_TRACK_ALPHA = 0.3
_SYMBOL_SIZE = 0.03
_PAUSE_CORNER_SIZE = 0.022
_SHADOW_ALPHA = 0.5
_PREVIEW_CENTRE = 0.45  # vertical centre of the card text, of the height
_LINE_GAP = 0.6  # between card lines, in units of the small text height
# A long service line (an error with a path) wraps, but may not push the
# lines below it or the shutdown bar off the screen.
_SERVICE_MAX_LINES = 3

# Text textures kept, least recently used dropped first: at full speed
# the time label changes every refresh.
_TEXT_CACHE_SIZE = 32


@dataclass(frozen=True)
class DisplayConfig:
    """The physical display and how pictures are turned onto it.

    rotation turns the logical picture onto the panel, frame_rotation turns
    recorded frames into the logical picture; both clockwise in degrees,
    0/90/180/270.
    """

    size: tuple[int, int]
    fullscreen: bool = False
    rotation: int = 0
    frame_rotation: int = 0
    font_dir: Path = FONT_DIR
    title_font: str = "IBMPlexSerif-Regular.ttf"
    mono_font: str = "IBMPlexMono-Regular.ttf"


class Renderer:  # pylint: disable=too-many-instance-attributes
    """Owns the window; draw() then present() once per displayed frame."""

    def __init__(self, config: DisplayConfig) -> None:
        if config.rotation % 90 or config.frame_rotation % 90:
            raise ValueError("rotations must be multiples of 90 degrees")
        self._config = config
        width, height = config.size
        self._logical = (
            (height, width) if config.rotation % 180 else (width, height)
        )
        pygame.display.init()
        pygame.font.init()
        self._fonts = self._load_fonts()
        self._window = pygame.Window(
            TITLE, size=config.size, fullscreen=config.fullscreen
        )
        self._renderer = video.Renderer(
            self._window, vsync=True, target_texture=True
        )
        self._renderer.draw_blend_mode = pygame.BLENDMODE_BLEND
        self._canvas = video.Texture(
            self._renderer,
            self._logical,
            target=True,
            scale_quality=video.SCALEQUALITY_LINEAR,
        )
        self._backdrop = self._gradient()
        self._frame: Frame | None = None
        self._frame_texture: video.Texture | None = None
        self._texts: OrderedDict[tuple[str, str], video.Texture] = OrderedDict()
        logger.info(
            "display %dx%d, rotation %d, frame rotation %d, fullscreen %s",
            width,
            height,
            config.rotation,
            config.frame_rotation,
            config.fullscreen,
        )

    def draw(self, view: View, frame: Frame | None, crop: Crop | None) -> None:
        """Draw the view into the back buffer; frame and crop of its scene."""
        renderer = self._renderer
        renderer.target = self._canvas
        renderer.draw_color = BLACK
        renderer.clear()
        if view.service is not None:
            self._draw_service(view.service)
        elif view.empty:
            width, height = self._logical
            self._text("title", TITLE, 1.0, center=(width / 2, height / 2))
        else:
            if frame is not None:
                self._draw_frame(frame, crop or Crop())
            if view.dim > 0:
                self._fill((0, 0, *self._logical), BLACK, view.dim)
            if view.preview is not None and view.preview.alpha > 0:
                self._draw_preview(view.preview)
            if view.overlay is not None and view.overlay.alpha > 0:
                self._draw_overlay(view.overlay)
        if view.paused and view.service is None:
            self._draw_pause_corner()
        renderer.target = None
        renderer.draw_color = BLACK
        renderer.clear()
        width, height = self._config.size
        logical_w, logical_h = self._logical
        self._canvas.draw(
            dstrect=(
                (width - logical_w) / 2,
                (height - logical_h) / 2,
                logical_w,
                logical_h,
            ),
            angle=self._config.rotation,
        )

    def present(self) -> None:
        """Show the drawn frame; waits for vsync."""
        self._renderer.present()

    def to_surface(self) -> pygame.Surface:
        """The physical screen as drawn; call after draw, before present."""
        return self._renderer.to_surface()

    def close(self) -> None:
        """Free the textures, the GPU renderer and the window."""
        self._texts.clear()
        self._frame = None
        self._frame_texture = None
        # Textures before their renderer, the renderer before its window.
        del self._canvas, self._backdrop, self._renderer
        self._window.destroy()

    def _load_fonts(self) -> dict[str, pygame.font.Font]:
        config = self._config
        height = self._logical[1]
        styles = {
            "title": (config.title_font, _TITLE_SIZE),
            "description": (config.title_font, _DESCRIPTION_SIZE),
            "small": (config.mono_font, _SMALL_SIZE),
            "time": (config.mono_font, _TIME_SIZE),
        }
        fonts = {}
        for name, (file_name, size) in styles.items():
            path = config.font_dir / file_name
            if not path.is_file():
                raise FileNotFoundError(f"font file not found: {path}")
            font = pygame.font.Font(
                path, max(_MIN_FONT_PX, round(size * height))
            )
            if name in _WRAPPED_STYLES:
                font.align = pygame.FONT_CENTER
            fonts[name] = font
        return fonts

    def _gradient(self) -> video.Texture:
        """Black from transparent at the top to dark at the bottom."""
        steps = 64
        surface = pygame.Surface((1, steps), pygame.SRCALPHA)
        ramp = np.linspace(0, 1, steps) ** 1.5 * _BAND_DARKNESS * 255
        pygame.surfarray.pixels_alpha(surface)[0, :] = ramp.astype(np.uint8)
        texture = video.Texture(
            self._renderer,
            (1, steps),
            scale_quality=video.SCALEQUALITY_LINEAR,
        )
        texture.update(surface)
        texture.blend_mode = pygame.BLENDMODE_BLEND
        return texture

    def _draw_frame(self, frame: Frame, crop: Crop) -> None:
        if frame is not self._frame:
            texture = self._frame_texture
            if texture is None or (texture.width, texture.height) != (
                frame.width,
                frame.height,
            ):
                texture = video.Texture(
                    self._renderer,
                    (frame.width, frame.height),
                    streaming=True,
                    scale_quality=video.SCALEQUALITY_LINEAR,
                )
                self._frame_texture = texture
            texture.update(
                pygame.image.frombuffer(
                    frame.pixels, (frame.width, frame.height), "RGB"
                )
            )
            self._frame = frame
        # The crop is in recorded pixels, before the frame is turned; the
        # frame may be decoded smaller. Rounding up drops a decoded pixel
        # that is part inset.
        left = min(math.ceil(crop.left * frame.scale), frame.width - 1)
        top = min(math.ceil(crop.top * frame.scale), frame.height - 1)
        src_w = max(1, frame.width - math.ceil(crop.right * frame.scale) - left)
        src_h = max(
            1, frame.height - math.ceil(crop.bottom * frame.scale) - top
        )
        turned = self._config.frame_rotation % 180
        width, height = self._logical
        # Cover the screen; the render target cuts the excess, centred (O1).
        scale = max(
            width / (src_h if turned else src_w),
            height / (src_w if turned else src_h),
        )
        dst_w, dst_h = src_w * scale, src_h * scale
        self._frame_texture.draw(
            srcrect=(left, top, src_w, src_h),
            dstrect=((width - dst_w) / 2, (height - dst_h) / 2, dst_w, dst_h),
            angle=self._config.frame_rotation,
        )

    def _draw_preview(self, card: PreviewCard) -> None:
        width, height = self._logical
        lines = [("small", card.position_text), ("title", card.title)]
        if card.description:
            lines.append(("description", card.description))
        if card.duration_text:
            lines.append(("small", card.duration_text))
        textures = [self._text_texture(style, text) for style, text in lines]
        gap = self._fonts["small"].get_height() * _LINE_GAP
        total = sum(texture.height for texture in textures)
        top = height * _PREVIEW_CENTRE - (total + gap * len(lines)) / 2
        for texture in textures:
            self._blit(texture, card.alpha, midtop=(width / 2, top))
            top += texture.height + gap

    def _draw_overlay(self, overlay: Overlay) -> None:
        width, height = self._logical
        alpha = overlay.alpha
        band = height * _BAND_HEIGHT
        self._backdrop.alpha = round(255 * alpha)
        self._backdrop.draw(dstrect=(0, height - band, width, band))
        bar_h = max(2.0, height * _BAR_HEIGHT)
        margin = width * _MARGIN
        bar_y = height - margin - bar_h
        self._fill(
            (0, bar_y, width, bar_h), OFF_WHITE, alpha * _BAR_TRACK_ALPHA
        )
        progress = min(max(overlay.progress, 0.0), 1.0)
        self._fill((0, bar_y, width * progress, bar_h), OFF_WHITE, alpha)
        if overlay.bump > 0:
            glow = (0, bar_y - bar_h, width, bar_h * 3)
            self._fill(glow, AMBER, alpha * min(overlay.bump, 1.0))
        size = height * _SYMBOL_SIZE
        row_bottom = bar_y - margin / 2
        self._symbol(overlay.symbol, margin, row_bottom - size, size, alpha)
        if overlay.time_label:
            self._text(
                "time",
                overlay.time_label,
                alpha,
                midright=(width - margin, row_bottom - size / 2),
            )

    def _draw_pause_corner(self) -> None:
        width, height = self._logical
        size = height * _PAUSE_CORNER_SIZE
        margin = width * _MARGIN
        x, y = width - margin - size, margin
        # A shadow keeps the symbol readable over a bright frame.
        shadow = max(1.0, size / 12)
        self._pause(x + shadow, y + shadow, size, BLACK, _SHADOW_ALPHA)
        self._pause(x, y, size, OFF_WHITE, 1.0)

    def _draw_service(self, service: ServiceView) -> None:
        width, height = self._logical
        margin = width * _MARGIN
        top = margin
        # The small font is monospaced, so a character count is a width.
        columns = int((width - 2 * margin) / self._fonts["small"].size("0")[0])
        for line in service.lines:
            for part in textwrap.wrap(
                line,
                max(columns, 1),
                max_lines=_SERVICE_MAX_LINES,
                placeholder=" …",
            ):
                rect = self._text("small", part, 1.0, topleft=(margin, top))
                top = rect.bottom + rect.height * 0.3
        if service.shutdown_progress > 0:
            bar_h = height * _BAR_HEIGHT * 3
            bar_y = height - margin - bar_h
            track = (margin, bar_y, width - 2 * margin, bar_h)
            self._fill(track, OFF_WHITE, _BAR_TRACK_ALPHA)
            done = min(service.shutdown_progress, 1.0) * (width - 2 * margin)
            self._fill((margin, bar_y, done, bar_h), OFF_WHITE, 1.0)

    def _symbol(
        self, symbol: Symbol, x: float, y: float, size: float, alpha: float
    ) -> None:
        if symbol is Symbol.PAUSE:
            self._pause(x, y, size, OFF_WHITE, alpha)
            return
        self._set_colour(OFF_WHITE, alpha)
        if symbol is Symbol.PLAY:
            self._triangle(x, y, size * 0.9, size, pointing_right=True)
            return
        half = size * 0.6
        right = symbol is Symbol.FORWARD
        self._triangle(x, y, half, size, pointing_right=right)
        self._triangle(x + half, y, half, size, pointing_right=right)

    def _triangle(
        self, x: float, y: float, w: float, h: float, pointing_right: bool
    ) -> None:
        if pointing_right:
            self._renderer.fill_triangle((x, y), (x, y + h), (x + w, y + h / 2))
        else:
            self._renderer.fill_triangle(
                (x + w, y), (x + w, y + h), (x, y + h / 2)
            )

    def _pause(
        self,
        x: float,
        y: float,
        size: float,
        colour: tuple[int, int, int],
        alpha: float,
    ) -> None:
        bar_w = size * 0.32
        self._fill((x, y, bar_w, size), colour, alpha)
        self._fill((x + size - bar_w, y, bar_w, size), colour, alpha)

    def _fill(
        self,
        rect: tuple[float, float, float, float],
        colour: tuple[int, int, int],
        alpha: float,
    ) -> None:
        self._set_colour(colour, alpha)
        self._renderer.fill_rect(rect)

    def _set_colour(self, colour: tuple[int, int, int], alpha: float) -> None:
        self._renderer.draw_color = (*colour, round(255 * alpha))

    def _text(
        self, style: str, text: str, alpha: float, **anchor
    ) -> pygame.Rect:
        return self._blit(self._text_texture(style, text), alpha, **anchor)

    @staticmethod
    def _blit(texture: video.Texture, alpha: float, **anchor) -> pygame.Rect:
        rect = texture.get_rect(**anchor)
        texture.alpha = round(255 * alpha)
        texture.draw(dstrect=rect)
        return rect

    def _text_texture(self, style: str, text: str) -> video.Texture:
        # All text is off-white, so style and text decide the texture.
        key = (style, text)
        texture = self._texts.get(key)
        if texture is None:
            # Centred wrapped text is as wide as the wrap length, so only
            # the centred card texts wrap; the others keep their anchors.
            wrap = 0
            if style in _WRAPPED_STYLES:
                wrap = round(self._logical[0] * (1 - 2 * _MARGIN))
            surface = self._fonts[style].render(
                text, True, OFF_WHITE, wraplength=wrap
            )
            texture = video.Texture.from_surface(self._renderer, surface)
            self._texts[key] = texture
            if len(self._texts) > _TEXT_CACHE_SIZE:
                self._texts.popitem(last=False)
        self._texts.move_to_end(key)
        return texture
