#!/opt/mg400/.venv/bin/python
"""Bench entrypoint: see src/orchestrator/chip_transfer/cli.py and docs/agent-cli.en.md."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from orchestrator.chip_transfer.cli import pick_check_main  # noqa: E402

if __name__ == "__main__":
    sys.exit(pick_check_main())
