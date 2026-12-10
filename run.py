#!/usr/bin/env python3
"""Запуск «Биржевого робота».

    ./birzhevoy-robot              обычный запуск (реальный счёт БКС)
    ./birzhevoy-robot --demo       демо-режим: мок-счёт, отдельный журнал, ничего не уходит на биржу
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from birzhevoy_robot.app import main
except ImportError as exc:
    if "PyQt5" in str(exc):
        print("Не установлен PyQt5.\n"
              "Запустите установку из каталога проекта:\n"
              "    ./install.sh\n"
              "или вручную:\n"
              "    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt\n"
              "    .venv/bin/python run.py", file=sys.stderr)
        sys.exit(2)
    raise

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
