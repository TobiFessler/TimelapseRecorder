"""Player configuration from config.toml in the data dir (step 2.4)."""

import pygame
import pytest

from zeitmaschine.config import (
    CONFIG_FILE,
    Config,
    DisplaySettings,
    load_config,
)
from zeitmaschine.events import Button
from zeitmaschine.params import Params


def write_config(data_dir, text):
    """config.toml with the given text."""
    (data_dir / CONFIG_FILE).write_text(text, encoding="utf-8")


def test_missing_file_means_the_defaults(tmp_path):
    config = load_config(tmp_path)

    assert config == Config(tmp_path)
    assert config.keys == {
        pygame.K_a: Button.BACK,
        pygame.K_s: Button.PLAY,
        pygame.K_d: Button.FORWARD,
        pygame.K_w: Button.PREV,
        pygame.K_e: Button.NEXT,
    }
    assert (config.workers, config.cache_mb) == (3, 512)


def test_every_section_overrides_its_defaults(tmp_path):
    write_config(
        tmp_path,
        """
[display]
size = [1080, 1920]
fullscreen = false
rotation = 90
frame_rotation = 270

[params]
grund_fps = 25
rampe = 2

[loader]
workers = 4
cache_mb = 256

[keys]
play = "space"
next = "right"
""",
    )

    config = load_config(tmp_path)

    assert config.display == DisplaySettings((1080, 1920), False, 90, 270)
    assert config.params == Params(grund_fps=25, rampe=2.0)
    assert (config.workers, config.cache_mb) == (4, 256)
    assert config.keys[pygame.K_SPACE] is Button.PLAY
    assert config.keys[pygame.K_RIGHT] is Button.NEXT
    assert config.keys[pygame.K_a] is Button.BACK
    assert pygame.K_s not in config.keys


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("[dispaly]\nrotation = 90", "dispaly"),
        ("params = 3", "params"),
        ("[display]\nrotate = 90", "display.rotate"),
        ("[display]\nrotation = 45", "display.rotation"),
        ("[display]\nframe_rotation = true", "display.frame_rotation"),
        ("[display]\nsize = [1080]", "display.size"),
        ("[display]\nsize = [0, 1920]", "display.size"),
        ("[display]\nfullscreen = 1", "display.fullscreen"),
        ("[params]\ngrund_fsp = 25", "grund_fsp"),
        ("[params]\nrampe = -1", "rampe"),
        ("[loader]\nworkers = 0", "loader.workers"),
        ('[loader]\ncache_mb = "512"', "loader.cache_mb"),
        ("[loader]\ncache = 512", "loader.cache"),
        ('[keys]\nforwards = "d"', "keys.forwards"),
        ('[keys]\nplay = "spacebar"', "keys.play"),
        ("[keys]\nplay = 32", "keys.play"),
        ('[keys]\nplay = "a"', "keys.play: key 'a' is already back"),
        ('[keys]\nnext = "escape"', "keys.next: escape is taken"),
        ("[display\n", CONFIG_FILE),
    ],
)
def test_a_typo_raises_naming_the_key(tmp_path, text, named):
    write_config(tmp_path, text)

    with pytest.raises(ValueError, match=named) as raised:
        load_config(tmp_path)

    assert str(tmp_path / CONFIG_FILE) in str(raised.value)
