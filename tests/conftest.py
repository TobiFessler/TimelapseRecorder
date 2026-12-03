"""Shared test setup: Hypothesis profiles and a headless SDL driver."""

import os

from hypothesis import settings

# Later pygame tests must never open a window or need a display.
os.environ.setdefault("SDL_VIDEODRIVER", "offscreen")
# On macOS SDL gives every window an OpenGL context, which the offscreen
# driver can only create through EGL; with this hint it leaves the context
# to the caller and the renderer falls back to software.
os.environ.setdefault("SDL_VIDEO_EXTERNAL_CONTEXT", "1")

settings.register_profile("dev", settings())
settings.register_profile("ci", max_examples=2000, deadline=None)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))
