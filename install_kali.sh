#!/usr/bin/env bash
# Установка зависимостей «Биржевой робот» на Kali Linux.
set -e
echo "[*] Обновление списка пакетов (требует sudo)…"
sudo apt-get update
echo "[*] Установка python3-tk (Tkinter GUI)…"
sudo apt-get install -y python3-tk python3-pip
echo "[*] Установка Python-зависимостей…"
pip3 install -r "$(dirname "$0")/requirements.txt"
echo "[+] Готово. Запуск: python3 run.py"
