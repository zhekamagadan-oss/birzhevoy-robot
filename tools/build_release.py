#!/usr/bin/env python3
"""Сборка подписанного релиза в releases/ (manifest.json + update.brupdate).

Приватный ключ берётся из /home/user/birzhevoy_keys/update_signing_ed25519.pem (вне
репозитория). Публичный ключ уже встроен в приложение
(config.UPDATE_TRUSTED_PUBLIC_KEY_PEM) и используется для проверки подписи.

Для своего релиза замените REPO и используйте СВОЙ ключ (tools/gen_keys.py).
"""
import sys, json, hashlib, zipfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from birzhevoy_robot import config, update

# ⚠️ Репозиторий владельца (владелец/имя)
REPO = "zhekamagadan-oss/birzhevoy-robot"
APP_VERSION = config.APP_VERSION        # версия берётся из config.py (единый источник)
VERSION_CODE = config.APP_VERSION_CODE + 1  # следующий за текущим (10 -> 11)
BRANCH = "main"
KEY_PATH = Path("/home/user/birzhevoy_keys/update_signing_ed25519.pem")

EXCLUDE_DIRS = {".git", "data", "__pycache__", ".arena", "shots", "releases", ".venv"}
EXCLUDE_FILES = {".pyc", ".DS_Store"}


def collect():
    root = Path(__file__).resolve().parent.parent
    out = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root)
        if rel.parts[0] in EXCLUDE_DIRS:
            continue
        if rel.suffix in EXCLUDE_FILES:
            continue
        if rel.name in ("manifest.json", "update.brupdate"):
            continue
        out.append((rel, p))
    return root, out


def main():
    if not KEY_PATH.exists():
        print("НЕТ приватного ключа:", KEY_PATH,
              "\nСгенерируйте его: python3 tools/gen_keys.py")
        sys.exit(1)
    priv_pem = KEY_PATH.read_text()
    root, files = collect()
    rel_dir = root / "releases"
    rel_dir.mkdir(exist_ok=True)
    pkg = rel_dir / "update.brupdate"

    # собираем данные файлов в память
    file_data = {}
    manifest_files = []
    for rel, p in files:
        data = p.read_bytes()
        file_data[str(rel)] = data
        manifest_files.append({"path": str(rel), "size": len(data),
                               "sha256": hashlib.sha256(data).hexdigest(), "op": "replace"})

    manifest = {
        "product": "birzhevoy-robot",
        "version": APP_VERSION,
        "version_code": VERSION_CODE,
        "min_app_version_code": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "expires": None,
        "notes": "Автоматическая сборка релиза (подписано Ed25519).",
        "category": "UI",
        "files": manifest_files,
        "package_url": f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/releases/update.brupdate",
        "signature": None,
    }
    manifest["signature"] = update.sign_manifest(manifest, priv_pem)
    manifest_json = json.dumps(manifest, indent=2, ensure_ascii=False)

    # zip содержит и файлы, и манифест (манифест — транспортная часть пакета)
    with zipfile.ZipFile(pkg, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, data in file_data.items():
            zf.writestr(rel, data)
        zf.writestr("manifest.json", manifest_json)

    # отдельный manifest.json для raw-выгрузки приложением
    (rel_dir / "manifest.json").write_text(manifest_json)

    print(f"Собрано файлов: {len(manifest_files)}")
    print(f"manifest : {rel_dir / 'manifest.json'}")
    print(f"package  : {pkg} ({pkg.stat().st_size} байт)")
    print(f"Repo    : {REPO}  (если отличается — поправьте REPO в tools/build_release.py)")
    print("После пуша репозитория приложение найдёт этот релиз через «Проверить обновление».")


if __name__ == "__main__":
    main()
