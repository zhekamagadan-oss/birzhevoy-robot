#!/usr/bin/env bash
# Установка «Биржевого робота» на Kali Linux / Debian / Ubuntu.
# Создаёт локальное окружение .venv и ставит зависимости (PyQt5, requests, websocket-client).
set -euo pipefail

cd "$(dirname "$0")"
PYTHON="${PYTHON:-python3}"

echo "== Биржевой робот: установка =="

if ! command -v "$PYTHON" >/dev/null 2>&1; then
    echo "Не найден python3. Установите: sudo apt-get install -y python3 python3-venv python3-pip" >&2
    exit 1
fi

PY_VER="$($PYTHON -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
echo "Python: $PY_VER"

if ! "$PYTHON" -c 'import venv' >/dev/null 2>&1; then
    echo "Нет модуля venv. Выполните: sudo apt-get install -y python3-venv" >&2
    exit 1
fi

if [ ! -d .venv ]; then
    echo "Создаю окружение .venv…"
    "$PYTHON" -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip >/dev/null 2>&1 || true
pip install -r requirements.txt

# Системные библиотеки Qt (нужны для запуска окна). Ставим, если доступен apt.
if command -v apt-get >/dev/null 2>&1; then
    MISSING=""
    for lib in libgl1 libegl1 libxkbcommon0 libdbus-1-3 libfontconfig1 libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 libxcb-xinerama0; do
        if ! dpkg -s "$lib" >/dev/null 2>&1; then
            MISSING="$MISSING $lib"
        fi
    done
    if [ -n "$MISSING" ]; then
        echo "Для окна не хватает системных библиотек:$MISSING"
        echo "Запустите (понадобится пароль sudo):"
        echo "  sudo apt-get update && sudo apt-get install -y$MISSING"
    fi
fi

chmod +x birzhevoy-robot run.py 2>/dev/null || true
echo
echo "Готово. Запуск:"
echo "  ./birzhevoy-robot        # или: ./run.sh"
