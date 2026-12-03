"""Command line: `python -m zeitmaschine <command>`, see --help."""

import argparse
import logging
import sys
from pathlib import Path

from zeitmaschine import watcher
from zeitmaschine.app import Player, display_config, log_only_actions
from zeitmaschine.bench import bench
from zeitmaschine.config import DEFAULT_DATA_DIR, load_config
from zeitmaschine.import_frames import import_frames
from zeitmaschine.import_legacy import DEFAULT_LEGACY_DIR, import_legacy
from zeitmaschine.inputs import play_source
from zeitmaschine.migrations import MigrationError, migrate
from zeitmaschine.scenes import (
    DEFAULT_INTERVAL_S,
    MAX_INTERVAL_S,
    MIN_INTERVAL_S,
    SCENE_FILE,
    SCENES_DIR,
    Catalog,
    SceneError,
)
from zeitmaschine.system import linux_actions


# pylint: disable-next=too-many-return-statements
def main(argv: list[str] | None = None) -> int:
    """Run a subcommand; returns the exit code."""
    parser = _parser()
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
    if args.command == "record":
        # Here, not at the top: the recorder loads OpenCV, which the player
        # need not pay for at startup.
        from zeitmaschine.recorder import (  # pylint: disable=import-outside-toplevel
            record,
        )

        return record(config)
    if args.command == "scene":
        return _scene(args, config.data_dir, parser)
    if args.command == "import-legacy":
        return _import_legacy(args, config.data_dir)
    if args.command == "migrate":
        return _migrate(args, config.data_dir)
    if args.command == "watch-desktop":
        return watcher.run(config)
    display = display_config(config.display, args.windowed)
    catalog = Catalog(
        config.data_dir,
        live_frisch_intervalle=config.params.live_frisch_intervalle,
    )
    if args.command == "play":
        try:
            source = play_source(config)
        except ValueError as error:
            parser.error(str(error))
        actions = (
            linux_actions() if sys.platform == "linux" else log_only_actions()
        )
        Player(config, catalog, display, source, actions).run()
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


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="zeitmaschine")
    commands = parser.add_subparsers(dest="command", required=True)
    play_parser = commands.add_parser("play", help="run the player")
    bench_parser = commands.add_parser(
        "bench", help="measure P1 and P2 on one scene"
    )
    record_parser = commands.add_parser(
        "record", help="capture camera frames into the live scene"
    )
    scene_parser = commands.add_parser("scene", help="create or list scenes")
    scene_commands = scene_parser.add_subparsers(dest="action", required=True)
    new_parser = scene_commands.add_parser(
        "new", help="create a scene and make it the only live one"
    )
    new_parser.add_argument("title", help="shown on the preview card")
    list_parser = scene_commands.add_parser("list", help="list the scenes")
    import_parser = scene_commands.add_parser(
        "import-frames",
        help="import a folder of JPEG stills as a scene that is not live,"
        " or add its new stills to that scene",
    )
    import_parser.add_argument("dir", type=Path, help="folder of the stills")
    import_parser.add_argument(
        "--title", required=True, help="shown on the preview card"
    )
    for sub in (new_parser, import_parser):
        sub.add_argument(
            "--interval",
            type=float,
            metavar="S",
            help="seconds between frames, at least 1 (default 30)",
        )
    legacy_parser = commands.add_parser(
        "import-legacy",
        help="import the old installation's projects as scenes that are not"
        " live, or add their new frames",
    )
    legacy_parser.add_argument(
        "path",
        nargs="?",
        type=Path,
        help=f"the old projects folder (default {DEFAULT_LEGACY_DIR})",
    )
    migrate_parser = commands.add_parser(
        "migrate", help="bring the data folder to the current format"
    )
    for sub in (legacy_parser, migrate_parser):
        sub.add_argument(
            "--dry-run", action="store_true", help="only list what it would do"
        )
    watch_parser = commands.add_parser(
        "watch-desktop",
        help="while the desktop runs, |< and >| held return to the player"
        " (Linux)",
    )
    data_parsers = (play_parser, bench_parser, record_parser, new_parser)
    for sub in (
        *data_parsers,
        watch_parser,
        list_parser,
        import_parser,
        legacy_parser,
        migrate_parser,
    ):
        sub.add_argument(
            "--data-dir", type=Path, default=DEFAULT_DATA_DIR, metavar="D"
        )
    for sub in (play_parser, bench_parser):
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
    return parser


def _scene(
    args: argparse.Namespace, data_dir: Path, parser: argparse.ArgumentParser
) -> int:
    if args.action == "new":
        # pylint: disable-next=import-outside-toplevel
        from zeitmaschine.recorder import new_scene

        interval = (
            DEFAULT_INTERVAL_S if args.interval is None else args.interval
        )
        _check_interval(interval, parser)
        try:
            scene_id = new_scene(data_dir, args.title, interval)
        except ValueError as error:
            parser.error(str(error))
        print(f"{scene_id} is the live scene")
        return 0
    if args.action == "import-frames":
        if args.interval is not None:
            _check_interval(args.interval, parser)
        return _import_frames(args, data_dir)
    catalog = Catalog(data_dir)
    print("id\ttitle\tlive\tframes\tinterval_s")
    for info in catalog.scenes():
        scene = catalog.scene(info.id)
        interval = scene.meta.interval_s if scene else ""
        live = "live" if info.is_live else "-"
        print(
            f"{info.id}\t{info.title}\t{live}\t{info.frame_count}\t{interval}"
        )
    return 0


def _check_interval(interval: float, parser: argparse.ArgumentParser) -> None:
    # not >=, so NaN is refused as well.
    if not interval >= MIN_INTERVAL_S:
        parser.error(
            f"--interval {interval:g} is below the minimum of"
            f" {MIN_INTERVAL_S:g} s"
        )
    if interval > MAX_INTERVAL_S:
        parser.error(
            f"--interval {interval:g} is above the maximum of"
            f" {MAX_INTERVAL_S:g} s"
        )


def _import_frames(args: argparse.Namespace, data_dir: Path) -> int:
    try:
        result = import_frames(data_dir, args.dir, args.title, args.interval)
    except (ValueError, SceneError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if not (result.imported or result.skipped):
        print(f"{result.scene_id}: nothing new to import")
    else:
        print(
            f"{result.scene_id}: {result.imported} frames imported"
            f" ({result.linked} linked, {result.copied} copied),"
            f" {result.skipped} skipped"
        )
    return 0


def _import_legacy(args: argparse.Namespace, data_dir: Path) -> int:
    path = (args.path or DEFAULT_LEGACY_DIR).expanduser()
    if not path.is_dir():
        if args.path is None:
            print(
                f"Kein altes Projektverzeichnis unter {path} gefunden. Vom"
                " USB-Stick: zm import-legacy /media/xstage/<STICK>/projects",
                file=sys.stderr,
            )
        else:
            print(f"Verzeichnis {path} nicht gefunden.", file=sys.stderr)
        return 1
    try:
        results = import_legacy(data_dir, path, args.dry_run)
    except OSError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    done = "to import" if args.dry_run else "imported"
    for result in results:
        if result.error is not None:
            print(f"{result.project}: refused: {result.error}")
            continue
        skipped = f"{result.skipped} skipped"
        if result.unstamped:
            skipped += f" ({result.unstamped} without a readable time stamp)"
        scene_file = data_dir / SCENES_DIR / result.scene_id / SCENE_FILE
        if not (result.new_scene or scene_file.exists()):
            print(f"{result.project}: no scene, nothing importable, {skipped}")
            continue
        scene = "new" if result.new_scene else "existing"
        print(
            f"{result.project}: {scene} scene {result.scene_id},"
            f" {result.imported} frames {done} ({result.copied} copied),"
            f" {skipped}"
        )
    return 1 if any(result.error for result in results) else 0


def _migrate(args: argparse.Namespace, data_dir: Path) -> int:
    try:
        lines = migrate(data_dir, args.dry_run)
    except MigrationError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if not lines:
        print("data format is current")
    for line in lines:
        print(f"dry run: {line}" if args.dry_run else line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
