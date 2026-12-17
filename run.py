#!/usr/bin/env python3
"""启动桌面便签：python3 run.py [--new | --manager | --autostart]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from stickynotes.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
