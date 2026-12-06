#!/usr/bin/env python
"""入口：不装包也能直接跑。

    python run.py --simulate
    python run.py --config config.yaml
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from coursebot.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
