"""Sandbox entrypoint for predicted-stocks-week-01 (Meridian Quality Momentum).

Copies the bind receipt PREDICTED.json from the repository root to the
output directory. Live trading runs outside the sandbox (python/bot.py);
this program needs no network and no secrets.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def main() -> int:
    here = Path(__file__).resolve().parent
    bot_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", str(here)))
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    src = bot_dir / "PREDICTED.json"
    if not src.exists():
        src = here / "PREDICTED.json"
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copyfile(src, output_dir / "PREDICTED.json")
    except OSError as exc:
        print(f"copy failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
