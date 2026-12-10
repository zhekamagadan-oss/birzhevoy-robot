#!/usr/bin/env python3
"""Точка входа приложения с понятной подсказкой по Qt-зависимостям."""

import sys

try:
    from birzhevoy_robot.app import main
except ImportError as exc:
    message = str(exc)
    if "PyQt5" in message or "libGL.so" in message or "Qt" in message:
        print(
            "Не удалось загрузить Qt. Запустите ./install.sh и установите "
            "системные библиотеки, которые он подскажет (например, libgl1).",
            file=sys.stderr,
        )
        raise SystemExit(2) from exc
    raise

if __name__ == "__main__":
    raise SystemExit(main())
