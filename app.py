"""One-command launcher for AVSAI workspace."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from avsai.config import load_settings
from avsai.server import run_server


def main() -> None:
    settings = load_settings()
    run_server(settings)


if __name__ == "__main__":
    main()
