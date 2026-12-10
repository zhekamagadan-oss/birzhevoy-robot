#!/usr/bin/env bash
# Запуск «Биржевого робота» без активации окружения вручную.
set -euo pipefail
cd "$(dirname "$0")"

if [ -x ".venv/bin/python" ]; then
    exec .venv/bin/python run.py "$@"
fi

echo "Окружение .venv не найдено — запускаю установку…"
./install.sh
exec .venv/bin/python run.py "$@"
