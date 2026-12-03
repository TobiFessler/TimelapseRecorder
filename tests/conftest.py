"""Shared test setup: Hypothesis profiles and a headless SDL driver."""

import os

from hypothesis import settings

# Later pygame tests must never open a window or need a display.
os.environ.setdefault("SDL_VIDEODRIVER", "offscreen")

settings.register_profile("dev", settings())
settings.register_profile("ci", max_examples=2000, deadline=None)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))
