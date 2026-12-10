#!/usr/bin/env python3
"""Launcher нативного приложения «Биржевой робот» (Kali Linux, Python/Tkinter).

Запуск:
    python3 run.py
или:
    cd birzhevoy_robot && python3 -m birzhevoy_robot.ui.app
"""

from birzhevoy_robot.ui.app import main

if __name__ == "__main__":
    main()
