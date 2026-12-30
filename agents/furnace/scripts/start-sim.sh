#!/bin/sh
# Start a SIMULATED AI Chemistry Console for the furnace station on port 18772 (no hardware is touched).
# It runs the Console's own code in backend/ (a separate repository; `uv sync` there once). Each simulated
# device starts when it is taken: python3 -m tools.console --sim furnace take
# The tools reach it with --sim; the hub with QUMUS2_FURNACE=sim in .env.
cd "$(dirname "$0")/../backend" || exit 1
exec uv run python -m orchestrator serve --demo --port 18772 --base-path /lab/ "$@"
