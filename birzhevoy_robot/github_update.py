"""Проверка/загрузка обновлений из GitHub (ТЗ 2.5 / Приложение C).

Реализация «Проверить обновление» и «Установить обновление» поверх публичного
GitHub-репозитория владельца установки. Манифест и пакет .brupdate хранятся в каталоге
`releases/` репозитория и доступны по raw-ссылкам. Клиент проверяет подпись доверенным
ключом, SHA-256, anti-rollback и безопасность путей (через update.py) — ровно как при
ручном импорте. Никаких скриптов из пакета не выполняется.

Безопасность: HTTPS защищает транспорт, но не заменяет подпись релиза. Endpoint
(репозиторий) выбирает и контролирует владелец; при недоступности источника клиент
показывает «не удалось проверить», а не «обновлений нет».
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import requests

from . import config

DEFAULT_REPO = "zhekamagadan-oss/birzhevoy-robot"  # репозиторий владельца (по умолчанию)
BRANCH = "main"
MANIFEST_PATH = "releases/manifest.json"
PACKAGE_NAME = "update.brupdate"


def repo_slug() -> str:
    p = config.DATA_DIR / "repo.txt"
    if p.exists():
        s = p.read_text().strip()
        if s:
            return s
    return DEFAULT_REPO


def set_repo_slug(slug: str) -> None:
    config.ensure_dirs()
    (config.DATA_DIR / "repo.txt").write_text(slug.strip())


def manifest_raw_url(repo: Optional[str] = None, branch: str = BRANCH) -> str:
    return (f"https://raw.githubusercontent.com/{repo or repo_slug()}/"
            f"{branch}/{MANIFEST_PATH}")


def package_raw_url(repo: Optional[str] = None, branch: str = BRANCH) -> str:
    return (f"https://raw.githubusercontent.com/{repo or repo_slug()}/"
            f"{branch}/releases/{PACKAGE_NAME}")


def fetch_manifest(repo: Optional[str] = None, timeout: int = 12) -> dict:
    """Вернуть {'ok', 'status', 'manifest'? , 'reason'? , 'url'}."""
    url = manifest_raw_url(repo)
    try:
        r = requests.get(url, timeout=timeout)
        if r.status_code != 200:
            return {"ok": False, "status": "не удалось проверить",
                    "reason": f"HTTP {r.status_code} (manifest недоступен)"}
        try:
            m = r.json()
        except Exception as e:
            return {"ok": False, "status": "не удалось проверить",
                    "reason": f"manifest не JSON: {e}"}
        return {"ok": True, "status": "получен", "manifest": m, "url": url}
    except requests.RequestException as e:
        return {"ok": False, "status": "не удалось проверить", "reason": str(e)}


def compare_version(manifest: dict) -> dict:
    """Сравнить версию релиза с текущей (anti-rollback + min_app)."""
    rel_code = int(manifest.get("version_code", 0))
    rel_ver = manifest.get("version", "?")
    min_app = int(manifest.get("min_app_version_code", 1))
    if rel_code <= config.APP_VERSION_CODE:
        return {"update_available": False, "reason": "anti-rollback: релиз не новее текущей",
                "rel_code": rel_code, "rel_ver": rel_ver}
    if config.APP_VERSION_CODE < min_app:
        return {"update_available": False, "reason": f"текущая версия ниже min_app ({min_app})",
                "rel_code": rel_code, "rel_ver": rel_ver}
    return {"update_available": True, "rel_code": rel_code, "rel_ver": rel_ver,
            "notes": manifest.get("notes", "")}


def download_package(url_or_repo: str, dest: Path, timeout: int = 30) -> int:
    """Скачать пакет .brupdate. Аргумент — либо полный URL, либо repo-слуг для package_raw_url."""
    if url_or_repo.startswith("http"):
        url = url_or_repo
    else:
        url = package_raw_url(url_or_repo)
    r = requests.get(url, stream=True, timeout=timeout)
    r.raise_for_status()
    total = 0
    with open(dest, "wb") as f:
        for chunk in r.iter_content(8192):
            if chunk:
                f.write(chunk)
                total += len(chunk)
    return total
