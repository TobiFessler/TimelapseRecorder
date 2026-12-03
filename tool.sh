#!/usr/bin/env bash
# Developer commands for the Zeitmaschine project. Usage: ./tool.sh <command>
set -euo pipefail
cd "$(dirname "$0")"

PY_PATHS=(src tests tools)

usage() {
    echo "usage: $0 {init|run|test|test-slow|lint|fmt|lock|test-install" \
        "|openapi} [args...]" >&2
    exit 2
}

[[ $# -ge 1 ]] || usage
command=$1
shift

case "$command" in
    init)
        poetry install
        poetry run pre-commit install
        ;;
    run)
        poetry run python -m zeitmaschine "$@"
        ;;
    test)
        poetry run pytest "$@"
        ;;
    test-slow)
        # Exit code 5 means "no tests collected": fine while no slow tests exist.
        status=0
        HYPOTHESIS_PROFILE=ci poetry run pytest -m slow "$@" || status=$?
        [[ $status -eq 5 ]] && status=0
        exit "$status"
        ;;
    lint)
        poetry run black --check "${PY_PATHS[@]}"
        poetry run isort --check-only "${PY_PATHS[@]}"
        poetry run pylint "${PY_PATHS[@]}"
        ;;
    fmt)
        poetry run isort "${PY_PATHS[@]}"
        poetry run black "${PY_PATHS[@]}"
        ;;
    lock)
        # The runtime dependencies, pinned and hashed, for zm install.
        poetry export -f requirements.txt --only main -o requirements.lock
        ;;
    test-install)
        # zm install twice in a fresh 64-bit Trixie, as user xstage. A
        # container has no systemd, so the units are written, not enabled.
        docker run --rm --platform linux/arm64 -v "$PWD:/src:ro" \
            debian:trixie bash -euc '
            apt-get update -qq
            apt-get install -y -qq sudo python3 >/dev/null
            # On the Pi, systemd and udev bring these groups.
            groupadd --force input
            groupadd --force render
            useradd --create-home --groups sudo xstage
            echo "xstage ALL=(ALL) NOPASSWD:ALL" >/etc/sudoers.d/xstage
            mkdir -p /boot/firmware /etc/xdg/autostart
            printf "%s\n" "dtparam=audio=on" \
                "dtoverlay=gpio-key,gpio=22,keycode=1,label=Esc" \
                >/boot/firmware/config.txt
            echo "[Desktop Entry]" >/etc/xdg/autostart/timelapse.desktop
            checkout=/home/xstage/TimelapseRecorder
            mkdir "$checkout"
            tar -C /src --exclude=./.venv --exclude=./.git -cf - . |
                tar -C "$checkout" -xf -
            chown -R xstage: "$checkout"
            sudo -u xstage -H "$checkout/zm" install --no-systemd
            sudo -u xstage -H "$checkout/zm" install --no-systemd
            cat /boot/firmware/config.txt
            ls /etc/xdg/autostart /etc/systemd/system
        '
        ;;
    openapi)
        # The web API's schema, which the frontend's types come from.
        poetry run python tools/export_openapi.py
        ;;
    *)
        usage
        ;;
esac
