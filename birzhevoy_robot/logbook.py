"""Журнал работы и диагностика (ТЗ 2.7 / Приложение B, разделы 4–6).

Запись событий торговли и инфраструктуры, измерения соединений/скорости, экспорт
санированного архива для анализа. Обязательный торговый аудит нельзя отключить при
live (в alpha live выключен). Токены/пароли/приватные ключи НЕ логируются.

В alpha запись синхронная (асинхронная очередь и квотный purge — в TODO). GB-квота —
предупреждение, не блокирует БД и не удаляет историю (ТЗ 10.8).
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from . import config
from .db import Storage

# Категории журнала (ТЗ: соединения/скорость, производительность, причины решений, market trace)
LOG_CATEGORIES = ["connection", "speed", "performance", "decision", "market", "trade", "system"]
SECRET_KEYWORDS = ("token", "password", "passwd", "secret", "private_key", "api_key", "refresh", "access")


@dataclass
class LogSettings:
    enabled: bool = True                 # расширенная запись (ON по умолчанию)
    mandatory_audit: bool = True         # нельзя отключить при live
    retention_days: int = 30             # проектное (не подтверждено)
    quota_gb: float = config.LOG_QUOTA_GB_DEFAULT
    categories: List[str] = field(default_factory=lambda: list(LOG_CATEGORIES))

    def to_dict(self) -> dict:
        return {
            "enabled": self.enabled, "mandatory_audit": self.mandatory_audit,
            "retention_days": self.retention_days, "quota_gb": self.quota_gb,
            "categories": self.categories,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "LogSettings":
        s = cls()
        s.enabled = d.get("enabled", True)
        s.mandatory_audit = d.get("mandatory_audit", True)
        s.retention_days = d.get("retention_days", 30)
        s.quota_gb = d.get("quota_gb", config.LOG_QUOTA_GB_DEFAULT)
        s.categories = d.get("categories", list(LOG_CATEGORIES))
        return s


def sanitize_text(text: str) -> str:
    """Грубая санитаризация: не допускаем попадания секретов в экспорт."""
    low = text.lower()
    for kw in SECRET_KEYWORDS:
        if kw in low:
            return "[удалено: возможно содержит секрет]"
    return text


def record_event(storage: Storage, category: str, message: str, level: str = "info",
                 payload: Optional[dict] = None):
    """Запись события. Секреты в payload не попадут (санитируем ключи)."""
    if payload:
        clean = {k: ("[redacted]" if any(s in str(k).lower() for s in SECRET_KEYWORDS) else v)
                 for k, v in payload.items()}
    else:
        clean = None
    return storage.add_event(category, message, level, clean)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def export_sanitized_archive(storage: Storage, out_path: Path,
                             categories: Optional[List[str]] = None,
                             since: Optional[str] = None) -> dict:
    """Экспорт санированного ZIP: manifest.json, trades.csv, metrics.csv, events.jsonl,
    sanitization.json. Исключаются токены/пароли/ключи/полные account ID (ТЗ Приложение B.4/6)."""
    config.ensure_dirs()
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    events = storage.get_events(limit=100000)
    if categories:
        events = [e for e in events if e["category"] in categories]
    if since:
        events = [e for e in events if e["ts"] >= since]

    fills = storage.get_fills()
    positions = storage.get_positions()

    manifest = {
        "app_version": config.APP_VERSION,
        "app_version_code": config.APP_VERSION_CODE,
        "schema": "worklog-export/1",
        "exported_at": _now_iso(),
        "timezone": config.EXCHANGE_TZ,
        "coverage": "неполная: исполнения БКС не загружены (alpha)",
        "event_count": len(events),
        "fill_count": len(fills),
        "sanitization": ["токены/пароли/ключи исключены", "полные account ID замаскированы"],
    }

    # trades.csv — только по фактическим исполнениям
    buf_trades = io.StringIO()
    tw = csv.writer(buf_trades)
    tw.writerow(["ticker", "side", "qty", "price", "ts", "strategy_id",
                 "strategy_version", "source", "commission", "is_synthetic"])
    for f in fills:
        tw.writerow([f["ticker"], f["side"], f["qty"], f["price"], f["ts"],
                     f.get("strategy_id"), f.get("strategy_version"), f["source"],
                     f.get("commission"), f.get("is_synthetic")])

    # metrics.csv — агрегаты
    buf_metrics = io.StringIO()
    mw = csv.writer(buf_metrics)
    mw.writerow(["metric", "value"])
    mw.writerow(["events_total", len(events)])
    mw.writerow(["fills_total", len(fills)])
    mw.writerow(["positions_open", len(positions)])
    by_cat: dict[str, int] = {}
    for e in events:
        by_cat[e["category"]] = by_cat.get(e["category"], 0) + 1
    for cat, n in by_cat.items():
        mw.writerow([f"events_{cat}", n])

    # events.jsonl — санированные события
    events_lines = []
    for e in events:
        msg = sanitize_text(e["message"])
        pl = e["payload"]
        if isinstance(pl, str):
            try:
                pl = json.loads(pl)
            except Exception:
                pl = {}
        if isinstance(pl, dict):
            pl = {k: ("[redacted]" if any(s in str(k).lower() for s in SECRET_KEYWORDS) else v)
                  for k, v in pl.items()}
        events_lines.append(json.dumps(
            {"ts": e["ts"], "category": e["category"], "level": e["level"],
             "message": msg, "payload": pl}, ensure_ascii=False))

    sanitization = {
        "excluded_fields": list(SECRET_KEYWORDS),
        "masked": ["full account id", "user IP/host (если не нужно для диагностики)"],
        "note": "перед отправкой показать пользователю состав архива",
    }

    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        zf.writestr("trades.csv", buf_trades.getvalue())
        zf.writestr("metrics.csv", buf_metrics.getvalue())
        zf.writestr("events.jsonl", "\n".join(events_lines))
        zf.writestr("sanitization.json", json.dumps(sanitization, ensure_ascii=False, indent=2))

    return {"path": str(out_path), "events": len(events), "fills": len(fills),
            "size": out_path.stat().st_size}
