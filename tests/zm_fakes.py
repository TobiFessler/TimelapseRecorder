"""Fake system commands for tests/test_zm.py: `zm_fakes.py NAME ARGS...`.

Each fake appends NAME and ARGS as a line to $ZM_FAKE_LOG, separated by
the ASCII unit separator, and acts on a small machine state in
$ZM_FAKE_STATE (JSON), after the commands' documented behaviour as far as
zm uses it. Standard library only: it runs with python -I -S for speed.
sudo, sync and journalctl are shell scripts, as zm calls sudo often: sudo
logs and runs the rest, so files under the fake root really change.

The player is state["player"]: "beats" goes on beating, "silent" never
beats, "crashes" beats once per start and is restarted by systemd at each
sleep, "restarted" beats on from one start while systemd's NRestarts
grows, "early" beats on but names a start an hour ago. A started player
beats at once, or after state["first_frame_sleeps"] sleeps, then at each
sleep. A heartbeat of state["life"] names its commit, start and beats.
"""

import hashlib
import json
import os
import sys
import time
from pathlib import Path

SEPARATOR = "\x1f"
_TARGETS = ("zeitmaschine.target", "graphical.target")
_PLAYER = "zeitmaschine-player.service"
_FAKES = Path(__file__)


def main(name, args):
    """Log the call, then act as NAME; returns the exit code."""
    with open(os.environ["ZM_FAKE_LOG"], "a", encoding="utf-8") as log:
        log.write(SEPARATOR.join([name, *args]) + "\n")
    state_path = Path(os.environ["ZM_FAKE_STATE"])
    state = json.loads(state_path.read_text(encoding="utf-8"))
    code = _FAKES_BY_NAME.get(name, _nothing)(state, args)
    state_path.write_text(json.dumps(state), encoding="utf-8")
    return code


def _nothing(_state, _args):
    return 0


def _uname(state, _args):
    print(state["arch"])
    return 0


def _dpkg(state, _args):
    print(state["dpkg_arch"])
    return 0


def _dpkg_query(state, args):
    if args[-1] not in state["packages"]:
        print(f"dpkg-query: no packages found matching {args[-1]}")
        return 1
    print("installed", end="")
    return 0


def _apt_get(state, args):
    if args[0] == "install":
        state["packages"] += [a for a in args[1:] if not a.startswith("-")]
    return 0


def _id(state, args):
    if args == ["-u"]:
        print(state["uid"])
    elif args == ["-un"]:
        print(state["user"])
    else:
        print(" ".join(state["groups"]))
    return 0


def _usermod(state, args):
    state["groups"] += args[1].split(",")
    return 0


def _getent(state, args):
    print(f"{args[1]}:x:1000:1000::{state['home']}:/bin/bash")
    return 0


def _timedatectl(state, _args):
    print(state["timezone"])
    return 0


def _python3(state, args):
    if args == ["--version"]:
        print(f"Python {state['python']}")
        return 0
    # -m venv --system-site-packages DIR
    python = Path(args[-1], "bin", "python")
    python.parent.mkdir(parents=True)
    _write_fake(python, "venv-python")
    return 0


def _venv_python(state, args):
    if "--require-hashes" in args:
        lock = Path(args[-1]).read_text(encoding="utf-8")
        if state["pip_fails"] and state["pip_fails"] in lock:
            print("ERROR: THESE PACKAGES DO NOT MATCH THE HASHES")
            return 1
    if args[:2] == ["-m", "zeitmaschine"] and args[2] in state["failing"]:
        return 1
    return 0


def _beat(state, new_start=False):
    """The running player's next heartbeat; new_start: its first."""
    if new_start:
        commit = state["player_commit"] or state["head"]
        started = time.time() - (3600 if state["player"] == "early" else 0)
        state["life"] = {"commit": commit, "started": started, "beats": 0}
    state["life"]["beats"] += 1
    beat = Path(state["heartbeat"])
    beat.parent.mkdir(parents=True, exist_ok=True)
    beat.write_text(json.dumps(state["life"]) + "\n", encoding="utf-8")


def _sleep(state, _args):
    if _PLAYER not in state["active"]:
        return 0
    if state["first_frame_sleeps"]:
        state["first_frame_sleeps"] -= 1
        if not state["first_frame_sleeps"]:
            _beat(state, new_start=True)
        return 0
    if state["life"] is None:
        return 0
    if state["player"] in ("crashes", "restarted"):
        state["nrestarts"] += 1
    _beat(state, new_start=state["player"] == "crashes")
    return 0


def _systemctl(state, args):
    quiet = "--quiet" in args
    args = [a for a in args if a != "--quiet"]
    command, units = args[0], args[1:]
    if f"systemctl {command}" in state["broken"]:
        print(f"Job for {units[0]} failed.", file=sys.stderr)
        return 1
    if command in ("is-enabled", "is-active"):
        known = state["enabled" if command == "is-enabled" else "active"]
        if not quiet:
            print("yes" if units[0] in known else "no")
        return 0 if units[0] in known else 1
    if command == "enable":
        state["enabled"] += units
    elif command == "get-default":
        print(state["default"])
    elif command == "set-default":
        state["default"] = units[0]
    elif command == "isolate":
        state["active"] = [a for a in state["active"] if a not in _TARGETS]
        state["active"].append(units[0])
    elif command == "show":  # -p NRestarts --value UNIT
        print(state["nrestarts"])
    elif command == "start":
        _start(state, units[0])
    elif command == "stop":
        state["active"] = [a for a in state["active"] if a not in units]
    return 0


def _start(state, unit):
    state["active"].append(unit)
    if unit == _PLAYER:
        state["life"] = None
        if state["player"] != "silent" and not state["first_frame_sleeps"]:
            _beat(state, new_start=True)


def _git(state, args):
    repo = Path(args[1])
    args = args[2:]  # -C REPO
    if f"git {args[0]}" in state["broken"]:
        print(f"error: {args[0]} failed", file=sys.stderr)
        return 1
    if args[0] == "rev-parse":
        return _rev_parse(state, args[1:])
    if args[0] == "status":
        print(" M zm" if state["dirty"] else "", end="")
    elif args[0] == "show":  # REV:requirements.lock
        print(state["locks"][args[1].split(":")[0]], end="")
    elif args[:2] == ["diff", "--name-only"]:  # A B -- PATH...
        paths = args[args.index("--") + 1 :]
        for path in state["changed"]:
            if any(path == p or path.startswith(p + "/") for p in paths):
                print(path)
    elif args[0] == "describe":
        print(state["head"][:7])
    elif args[:2] == ["remote", "get-url"]:
        print(state["origin"])
    elif args[0] in ("pull", "reset"):
        state["head"] = state["upstream"] if args[0] == "pull" else args[-1]
        lock = state["locks"].get(state["head"])
        if lock is not None:
            (repo / "requirements.lock").write_text(lock, encoding="utf-8")
    return 0


def _rev_parse(state, args):
    if args == ["--abbrev-ref", "@{u}"]:
        if state["tracking"] is None:
            print("fatal: HEAD does not point to a branch", file=sys.stderr)
            return 128
        print(state["tracking"])
    elif args == ["--abbrev-ref", "HEAD"]:
        print(state["branch"])
    else:
        print(state["upstream" if args == ["@{u}"] else "head"])
    return 0


def _sha256sum(_state, _args):
    print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest(), " -")
    return 0


def _mv(_state, args):
    # GNU mv -T renames onto DEST even if it is a link to a directory.
    source, dest = [arg for arg in args if not arg.startswith("-")]
    os.replace(source, dest)
    return 0


_FAKES_BY_NAME = {
    "uname": _uname,
    "dpkg": _dpkg,
    "dpkg-query": _dpkg_query,
    "apt-get": _apt_get,
    "id": _id,
    "usermod": _usermod,
    "getent": _getent,
    "timedatectl": _timedatectl,
    "python3": _python3,
    "venv-python": _venv_python,
    "systemctl": _systemctl,
    "git": _git,
    "sleep": _sleep,
    "sha256sum": _sha256sum,
    "mv": _mv,
}

_LOG_CALL = """{
  printf %s NAME
  for arg in "$@"; do printf '\\037%s' "$arg"; done
  printf '\\n'
} >>"$ZM_FAKE_LOG"
"""
_SH_FAKES = {
    "sudo": """while :; do
  case $1 in -u) shift 2 ;; -*) shift ;; *) break ;; esac
done
exec "$@"
""",
    "sync": "",
    "journalctl": "",
}


def _write_fake(path, name):
    """An executable that runs this file as fake NAME."""
    path.write_text(
        f'#!/bin/sh\nexec "{sys.executable}" -I -S "{_FAKES}" {name} "$@"\n',
        encoding="utf-8",
    )
    path.chmod(0o755)


def install(bin_dir):
    """Every fake as an executable in bin_dir."""
    bin_dir.mkdir()
    for name in _FAKES_BY_NAME:
        _write_fake(bin_dir / name, name)
    for name, script in _SH_FAKES.items():
        path = bin_dir / name
        log_call = _LOG_CALL.replace("NAME", name)
        path.write_text(f"#!/bin/sh\n{log_call}{script}", encoding="utf-8")
        path.chmod(0o755)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
