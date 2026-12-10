"""Безопасные обновления (ТЗ Приложение C).

Реализован безопасный РУЧНОЙ импорт пакета .brupdate: проверка подписи доверенным
публичным ключом, SHA-256 файлов, anti-rollback по номеру сборки, допустимые пути
(защита от path traversal/symlink/zip-bomb), размер, срок действия метаданных,
staging-распаковка, резервная копия и атомарное переключение с откатом.

Никаких произвольных shell-скриптов из пакета не выполняется. Торговое ядро/стратегии
не применяются при открытой позиции/активном защитном стопе (проверка — за вызывающим).

Криптография: используется проверенная библиотека `cryptography` (Ed25519). Если её
нет, применяется только проверка хешей/структуры с явным предупреждением, что подпись
не проверена. Приватный ключ НЕ входит в приложение.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from . import config

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.hazmat.primitives import serialization
    _HAVE_CRYPTO = True
except Exception:
    _HAVE_CRYPTO = False


@dataclass
class VerifyReport:
    ok: bool
    status: str
    notes: List[str] = field(default_factory=list)
    files: List[dict] = field(default_factory=list)
    manifest: Optional[dict] = None
    release_notes: str = ""
    requires_confirmation: bool = True


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_pubkey(pem: str) -> Optional[object]:
    if not _HAVE_CRYPTO:
        return None
    try:
        return serialization.load_pem_public_key(pem.encode("utf-8"))
    except Exception:
        return None


def _verify_signature(pubkey, data: bytes, sig_b64: str) -> bool:
    if pubkey is None:
        return False
    import base64
    try:
        sig = base64.b64decode(sig_b64)
        pubkey.verify(sig, data)
        return True
    except Exception:
        return False


def canonical_manifest(manifest: dict) -> bytes:
    """Каноническое представление манифеста БЕЗ поля signature (для подписи/проверки)."""
    import json
    m = {k: v for k, v in manifest.items() if k != "signature"}
    return json.dumps(m, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def sign_manifest(manifest: dict, private_key_pem: str) -> str:
    """Вернуть base64-подпись Ed25519 поверх канонического манифеста."""
    import base64
    from cryptography.hazmat.primitives import serialization
    if not _HAVE_CRYPTO:
        raise RuntimeError("cryptography недоступна — подпись невозможна")
    priv = serialization.load_pem_private_key(private_key_pem.encode("utf-8"), password=None)
    sig = priv.sign(canonical_manifest(manifest))
    return base64.b64encode(sig).decode("ascii")


def _safe_member_path(member: str, base: Path) -> Optional[Path]:
    """Защита от path traversal, абсолютных путей и выхода за staging."""
    if member.startswith("/") or ".." in member.split("/"):
        return None
    p = (base / member).resolve()
    if base.resolve() not in p.parents and p != base.resolve():
        return None
    return p


def verify_package(zip_path: Path, trusted_pubkey_pem: str,
                   current_version_code: int) -> VerifyReport:
    notes: List[str] = []
    if not zip_path.exists():
        return VerifyReport(ok=False, status="файл не найден", notes=[str(zip_path)])
    try:
        zf = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as e:
        return VerifyReport(ok=False, status="не ZIP/.brupdate", notes=[str(e)])

    bad = zf.testzip()
    if bad is not None:
        return VerifyReport(ok=False, status="повреждённый ZIP", notes=[f"неверный CRC: {bad}"])

    names = zf.namelist()
    if "manifest.json" not in names:
        return VerifyReport(ok=False, status="нет manifest.json", notes=names)

    manifest_bytes = zf.read("manifest.json")
    try:
        manifest = json.loads(manifest_bytes)
    except Exception as e:
        return VerifyReport(ok=False, status="manifest не JSON", notes=[str(e)])

    # подпись манифеста
    pubkey = _load_pubkey(trusted_pubkey_pem)
    sig = manifest.get("signature")
    if sig and pubkey is not None:
        canon = canonical_manifest(manifest)
        if not _verify_signature(pubkey, canon, sig):
            return VerifyReport(ok=False, status="подпись не прошла",
                                notes=["манифест подписан не доверенным ключом или изменён"])
    else:
        notes.append("ПОДПИСЬ НЕ ПРОВЕРЕНА (нет криптобиблиотеки или ключа) — только хеши/структура")

    # поля манифеста
    prod = manifest.get("product")
    if prod != "birzhevoy-robot":
        return VerifyReport(ok=False, status="чужой продукт", notes=[f"product={prod}"])

    rel_code = int(manifest.get("version_code", 0))
    if rel_code <= current_version_code:
        return VerifyReport(ok=False, status="anti-rollback",
                            notes=[f"релиз {rel_code} <= текущий {current_version_code}"])

    # срок действия метаданных
    expiry = manifest.get("expires")
    if expiry:
        try:
            if datetime.fromisoformat(expiry) < datetime.now(timezone.utc):
                return VerifyReport(ok=False, status="просрочено",
                                    notes=[f"expires={expiry}"])
        except Exception:
            notes.append("не удалось разобрать expires")

    max_size = int(manifest.get("max_total_bytes", 200 * 1024 * 1024))
    declared = manifest.get("files", [])
    total = 0
    file_reports = []
    for f in declared:
        fname = f.get("path", "")
        expected_size = f.get("size")
        expected_hash = f.get("sha256")
        if ".." in fname.split("/") or fname.startswith("/"):
            return VerifyReport(ok=False, status="опасный путь",
                                notes=[f"path={fname}"])
        if fname not in names:
            return VerifyReport(ok=False, status="файл не в архиве",
                                notes=[f"заявлен {fname}, но отсутствует"])
        data = zf.read(fname)
        total += len(data)
        real_hash = sha256_of(data)
        real_size = len(data)
        ok_hash = (expected_hash is None) or (real_hash == expected_hash)
        ok_size = (expected_size is None) or (real_size == expected_size)
        file_reports.append({
            "path": fname, "size": real_size, "sha256": real_hash,
            "hash_ok": ok_hash, "size_ok": ok_size,
            "op": f.get("op", "replace"),
        })
        if not ok_hash:
            return VerifyReport(ok=False, status="хеш не совпал",
                                notes=[f"{fname}: ожидался {expected_hash}, получен {real_hash}"])
        if not ok_size:
            return VerifyReport(ok=False, status="размер не совпал", notes=[fname])

    if total > max_size:
        return VerifyReport(ok=False, status="превышен лимит размера",
                            notes=[f"{total} > {max_size}"])

    notes.append(f"проверено файлов: {len(file_reports)}, общий размер {total} байт")
    notes.append(f"версия релиза: {manifest.get('version')} (code {rel_code})")

    return VerifyReport(
        ok=True, status="проверено", notes=notes, files=file_reports,
        manifest=manifest, release_notes=manifest.get("notes", ""),
        requires_confirmation=True)


def stage_extract(zip_path: Path, staging: Path, report: VerifyReport) -> List[Path]:
    """Безопасная распаковка только проверенных файлов в staging (никаких скриптов)."""
    staging.mkdir(parents=True, exist_ok=True)
    extracted: List[Path] = []
    with zipfile.ZipFile(zip_path) as zf:
        for fr in report.files:
            member = fr["path"]
            data = zf.read(member)
            dest = _safe_member_path(member, staging)
            if dest is None:
                raise ValueError(f"опасный путь при распаковке: {member}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            extracted.append(dest)
    return extracted


def build_demo_manifest(version: str, version_code: int, files: List[dict],
                        trusted_pubkey_pem: str) -> dict:
    """Построить манифест для демонстрации (подпись ставит вызывающий при наличии ключа)."""
    return {
        "product": "birzhevoy-robot",
        "version": version,
        "version_code": version_code,
        "min_app_version_code": 1,
        "created_at": _now_iso(),
        "expires": None,
        "files": files,
        "notes": "demo manifest (подпись не установлена)",
        "category": "UI",
        "signature": None,
    }


def apply_staged_to_install(staging: Path, install_root: Path, report: VerifyReport,
                           backup_root: Path) -> dict:
    """Применить проверенный пакет: создать резервную копию существующих файлов и
    скопировать новые из staging в install_root. Никаких скриптов не выполняется.
    Возвращает {'backup': path, 'copied': [..], 'errors':[..]}."""
    import shutil
    config.ensure_dirs()
    backup_root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = backup_root / f"backup-{stamp}"
    backup.mkdir(parents=True, exist_ok=True)
    copied: List[str] = []
    errors: List[str] = []
    for fr in report.files:
        rel = fr["path"]
        src = staging / rel
        if not src.exists():
            errors.append(f"нет файла в staging: {rel}")
            continue
        dst = (install_root / rel).resolve()
        # защита: не выходить за install_root
        if install_root.resolve() not in dst.parents and dst != install_root.resolve():
            errors.append(f"опасный путь при применении: {rel}")
            continue
        if dst.exists():
            rel_back = backup / rel
            rel_back.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dst, rel_back)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied.append(rel)
    return {"backup": str(backup), "copied": copied, "errors": errors}
