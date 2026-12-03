#!/usr/bin/env bash
# Developer commands for the Zeitmaschine project. Usage: ./tool.sh <command>
set -euo pipefail
cd "$(dirname "$0")"

PY_PATHS=(src tests tools)

usage() {
    echo "usage: $0 {init|run|test|test-slow|lint|fmt} [args...]" >&2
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
    *)
        usage
        ;;
esac
