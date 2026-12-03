"""Command line: `python -m zeitmaschine play|bench`."""

import argparse
import logging
import sys
from pathlib import Path

from zeitmaschine.app import Player, display_config, log_only_actions
from zeitmaschine.bench import bench
from zeitmaschine.config import DEFAULT_DATA_DIR, load_config
from zeitmaschine.inputs import KeyboardSource
from zeitmaschine.scenes import Catalog


def main(argv: list[str] | None = None) -> int:
    """Run a subcommand; returns the exit code."""
    parser = argparse.ArgumentParser(prog="zeitmaschine")
    commands = parser.add_subparsers(dest="command", required=True)
    play_parser = commands.add_parser("play", help="run the player")
    bench_parser = commands.add_parser(
        "bench", help="measure P1 and P2 on one scene"
    )
    for sub in (play_parser, bench_parser):
        sub.add_argument(
            "--data-dir", type=Path, default=DEFAULT_DATA_DIR, metavar="D"
        )
        sub.add_argument(
            "--windowed", action="store_true", help="a 540x960 window"
        )
    bench_parser.add_argument(
        "--p1-seconds",
        type=float,
        default=600.0,
        metavar="N",
        help="time played at 1x for P1 (spec: 10 min)",
    )
    bench_parser.add_argument(
        "--p2-seconds",
        type=float,
        default=30.0,
        metavar="N",
        help="time scrubbed at SPUL_MAX for P2",
    )
    bench_parser.add_argument(
        "--scene", metavar="ID", help="scene to play (default: the longest)"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        config = load_config(args.data_dir.expanduser())
    except ValueError as error:
        parser.error(str(error))
    display = display_config(config.display, args.windowed)
    catalog = Catalog(config.data_dir)
    if args.command == "play":
        source = KeyboardSource(config.keys)
        Player(config, catalog, display, source, log_only_actions()).run()
        return 0
    try:
        result = bench(
            config,
            catalog,
            display,
            args.p1_seconds,
            args.p2_seconds,
            scene_id=args.scene,
        )
    except ValueError as error:
        parser.error(str(error))
    for line in result.lines:
        print(line)
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
