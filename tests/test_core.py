"""Головые тесты ядра (без GUI и сети).

Запуск:  python3 -m pytest tests/test_core.py -q
   или:   python3 tests/test_core.py
"""

import io
import os
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest

# путь к пакету
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from birzhevoy_robot import config
from birzhevoy_robot import db, indicators, strategies as st, reports as rep
from birzhevoy_robot import knowledge, bcs, market, logbook, update


@pytest.fixture()
def storage(tmp_path):
    s = db.Storage(tmp_path / "t.sqlite")
    yield s
    s.close()


def test_db_assignment_and_history(storage):
    storage.set_assignment("SBER", "По каналу", True, "Приоритетный")
    a = storage.get_assignment("SBER")
    assert a["strategy"] == "По каналу"
    assert a["enabled"] == 1
    hist = storage.assignment_history("SBER")
    assert len(hist) >= 1


def test_reports_closed_cycles_and_summary(storage):
    # один прибыльный цикл SBER (BUY 100@280, SELL 100@284)
    storage.add_fill(ticker="SBER", side="BUY", qty=100, price=280.0,
                     ts="2026-06-01T10:00:00+00:00", strategy_id="По стакану",
                     strategy_version="0.1", source="manual", commission=1.0)
    storage.add_fill(ticker="SBER", side="SELL", qty=100, price=284.0,
                     ts="2026-06-01T14:00:00+00:00", strategy_id="По стакану",
                     strategy_version="0.1", source="manual", commission=1.0)
    cycles = rep.build_closed_cycles(storage, ticker="SBER")
    assert len(cycles) == 1
    c = cycles[0]
    assert c.qty == 100
    assert c.net == pytest.approx((284 - 280) * 100 - 2.0)  # 400 - 2 = 398
    s = rep.summarize(cycles)
    assert s.total_closed == 1 and s.profitable == 1 and s.win_rate == 100.0


def test_indicators_keltner_and_breakout():
    # длина канала совпадает с числом баров
    candles0 = [{"o": 100, "h": 102, "l": 99, "c": 100}]
    assert len(indicators.keltner_channel(candles0, ema_period=2, atr_period=2, k=2.0)) == 1

    # изолированная проверка детектора пробоя: цена выше верхней границы канала
    from birzhevoy_robot.indicators import ChannelResult
    channels = [ChannelResult(mid=100, upper=105, lower=95, ema_period=2,
                              atr_period=2, k=2.0) for _ in range(3)]
    candles = [
        {"o": 100, "h": 110, "l": 99, "c": 108},
        {"o": 108, "h": 112, "l": 107, "c": 110},
        {"o": 110, "h": 115, "l": 109, "c": 113},
    ]
    cands = indicators.detect_channel_breakout(candles, channels, buffer_ticks=0.0, confirm_bars=1)
    assert any(c.direction == "LONG" for c in cands)
    # подтверждение: цена остаётся вне границы на следующем баре
    assert all(c.confirmed for c in cands if c.direction == "LONG")


def test_orchestrator_blocks_without_fresh_data():
    from birzhevoy_robot.strategies import MarketContext, run_orchestrator
    ctx = MarketContext(data_fresh=False)
    res = run_orchestrator(ctx, strategy="По каналу", automation="Только сигналы")
    assert res.state.value == "BLOCK_DATA"
    assert res.explain_no_entry


def test_knowledge_cards_have_sources():
    cards = knowledge.get_cards()
    assert len(cards) >= 8
    for c in cards:
        assert c.sources
        assert c.evidence in ("research", "concept", "conflicting")


def test_bcs_no_network_graceful():
    client = bcs.BcsClient()
    assert client.exchange_token() is False
    pf = client.get_portfolio()
    assert pf.error is not None
    # секреты очищаются
    client.set_refresh_token("dummy")
    assert client.has_refresh_token
    client.clear_secrets()
    assert not client.has_refresh_token


def test_market_csv_load(tmp_path):
    csv = tmp_path / "c.csv"
    csv.write_text("ts,o,h,l,c,v\n2026-01-01T10:00,a,202,199,201,100\n".replace("a", "200"))
    candles = market.load_candles_csv(csv)
    assert len(candles) == 1
    assert candles[0].c == 201.0


def test_logbook_export_sanitized(storage, tmp_path):
    storage.add_event("system", "test event with token=SECRET123", level="info")
    storage.add_fill(ticker="SBER", side="BUY", qty=10, price=1.0, ts="2026-06-01T10:00:00+00:00")
    out = tmp_path / "log.zip"
    res = logbook.export_sanitized_archive(storage, out, categories=["system"])
    assert out.exists()
    assert res["events"] >= 1
    # проверяем, что секрет не попал в архив
    with zipfile.ZipFile(out) as zf:
        data = zf.read("events.jsonl").decode("utf-8")
        assert "SECRET123" not in data  # должен быть замаскирован/удалён


def test_update_verify_package(tmp_path):
    # строим минимальный .brupdate без подписи (fallback: хеши/структура)
    pkg = tmp_path / "upd.brupdate"
    file_bytes = b"print('hello')\n"
    manifest = {
        "product": "birzhevoy-robot",
        "version": "0.9.0",
        "version_code": config.APP_VERSION_CODE + 1,
        "files": [{"path": "app_patch.py", "size": len(file_bytes),
                   "sha256": update.sha256_of(file_bytes), "op": "replace"}],
        "notes": "demo",
        "signature": None,
    }
    with zipfile.ZipFile(pkg, "w") as zf:
        zf.writestr("manifest.json", __import__("json").dumps(manifest))
        zf.writestr("app_patch.py", file_bytes)
    rep = update.verify_package(pkg, config.UPDATE_TRUSTED_PUBLIC_KEY_PEM, config.APP_VERSION_CODE)
    assert rep.ok is True
    assert rep.status == "проверено"
    # anti-rollback: тот же version_code должен отклоняться
    manifest2 = dict(manifest, version_code=config.APP_VERSION_CODE)
    pkg2 = tmp_path / "upd2.brupdate"
    with zipfile.ZipFile(pkg2, "w") as zf:
        zf.writestr("manifest.json", __import__("json").dumps(manifest2))
        zf.writestr("app_patch.py", file_bytes)
    rep2 = update.verify_package(pkg2, config.UPDATE_TRUSTED_PUBLIC_KEY_PEM, config.APP_VERSION_CODE)
    assert rep2.ok is False
    assert rep2.status == "anti-rollback"


def test_github_compare_version():
    from birzhevoy_robot import github_update as gh
    newer = {"version_code": config.APP_VERSION_CODE + 1, "min_app_version_code": 1, "version": "x"}
    assert gh.compare_version(newer)["update_available"] is True
    older = {"version_code": config.APP_VERSION_CODE, "min_app_version_code": 1, "version": "x"}
    assert gh.compare_version(older)["update_available"] is False
    # несовместимо: min_app выше текущей
    incompat = {"version_code": config.APP_VERSION_CODE + 5, "min_app_version_code": config.APP_VERSION_CODE + 10}
    assert gh.compare_version(incompat)["update_available"] is False


def test_update_apply_roundtrip(tmp_path):
    # используем собранный релиз (реально подписанный) из releases/
    pkg = ROOT / "releases" / "update.brupdate"
    if not pkg.exists():
        pytest.skip("релиз не собран (запустите tools/build_release.py)")
    rep = update.verify_package(pkg, config.UPDATE_TRUSTED_PUBLIC_KEY_PEM, config.APP_VERSION_CODE)
    assert rep.ok is True
    staging = tmp_path / "staging"
    extracted = update.stage_extract(pkg, staging, rep)
    assert len(extracted) >= 1
    install = tmp_path / "install"
    (install / "birzhevoy_robot").mkdir(parents=True)
    res = update.apply_staged_to_install(staging, install, rep, tmp_path / "backup")
    assert len(res["copied"]) == len(rep.files)
    # файл действительно скопирован
    assert (install / rep.files[0]["path"]).exists()
    assert (tmp_path / "backup").exists()


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
