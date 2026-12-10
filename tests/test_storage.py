"""Данные на диске (SPEC §5): настройки пишутся атомарно, журнал переживает перезапуск."""

from __future__ import annotations

import json
import pathlib
import tempfile
from unittest import TestCase

from birzhevoy_robot.core import Direction, Trade, TradeStatus
from birzhevoy_robot.journal import Journal
from birzhevoy_robot.storage import Settings, load_settings, save_settings


class TestSettings(TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.tmp.name) / "settings.json"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_roundtrip(self) -> None:
        settings = Settings(refresh_token="secret", ticker="GAZP", timeframe="M15",
                            panels=[200, 400, 380], risk_agreed=True)
        save_settings(settings, self.path)
        loaded = load_settings(self.path)
        self.assertEqual(loaded.refresh_token, "secret")
        self.assertEqual(loaded.ticker, "GAZP")
        self.assertEqual(loaded.timeframe, "M15")
        self.assertEqual(loaded.panels, [200, 400, 380])
        self.assertTrue(loaded.risk_agreed)

    def test_token_not_saved_when_disabled(self) -> None:
        settings = Settings(refresh_token="secret", remember_token=False)
        save_settings(settings, self.path)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertNotIn("refresh_token", data)

    def test_broken_file_gives_defaults(self) -> None:
        self.path.write_text("{ это не json", encoding="utf-8")
        settings = load_settings(self.path)
        self.assertEqual(settings.ticker, "SBER")
        self.assertTrue(settings.watchlist)

    def test_token_from_environment_wins(self) -> None:
        """Токен можно передать окружением — тогда на диск он не попадает."""
        import os
        from unittest import mock
        save_settings(Settings(refresh_token=""), self.path)
        with mock.patch.dict(os.environ, {"BIRZHEVOY_TOKEN": "from-env"}):
            self.assertEqual(load_settings(self.path).refresh_token, "from-env")
        self.assertEqual(load_settings(self.path).refresh_token, "")

    def test_no_temp_files_left(self) -> None:
        save_settings(Settings(), self.path)
        leftovers = list(pathlib.Path(self.tmp.name).glob("*.tmp"))
        self.assertEqual(leftovers, [])


class TestJournal(TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.tmp.name) / "journal.sqlite3"
        self.journal = Journal(self.path)

    def tearDown(self) -> None:
        self.journal.close()
        self.tmp.cleanup()

    def trade(self, **kwargs) -> Trade:
        params = dict(direction=Direction.SELL, ticker="SBER", class_code="TQBR", lots=2,
                      lot_size=10, entry_price=300.0, stop_price=305.0, take_price=290.0)
        params.update(kwargs)
        return Trade(**params)

    def test_save_and_load_keeps_levels(self) -> None:
        trade = self.trade()
        self.journal.save(trade)
        loaded = self.journal.load()[0]
        self.assertEqual(loaded.stop, 305.0)
        self.assertEqual(loaded.take, 290.0)
        self.assertEqual(loaded.quantity, 20)
        self.assertIs(loaded.direction, Direction.SELL)

    def test_upsert_does_not_duplicate(self) -> None:
        trade = self.trade()
        self.journal.save(trade)
        trade.move_to(TradeStatus.ACTIVE)  # исполнение подтвердил портфель
        self.journal.save(trade)
        self.assertEqual(len(self.journal.load()), 1)

    def test_closed_trade_keeps_result(self) -> None:
        trade = self.trade()
        trade.move_to(TradeStatus.ACTIVE)  # исполнение подтвердил портфель
        trade.close(290.0, "тейк-профит")
        self.journal.save(trade)
        loaded = self.journal.load()[0]
        self.assertIs(loaded.status, TradeStatus.CLOSED)
        self.assertEqual(loaded.exit_reason, "тейк-профит")
        self.assertEqual(loaded.pnl_points, 10.0)

    def test_drift_and_warning_survive_restart(self) -> None:
        trade = self.trade()
        trade.move_to(TradeStatus.ACTIVE)  # исполнение подтвердил портфель
        trade.drifted = True
        trade.warning = "позиция закрыта вне робота"
        self.journal.save(trade)
        loaded = self.journal.load()[0]
        self.assertTrue(loaded.drifted)
        self.assertIn("вне робота", loaded.warning)

    def test_broken_payload_does_not_crash(self) -> None:
        trade = self.trade()
        self.journal.save(trade)
        self.journal._conn.execute("UPDATE trades SET payload='{oops'")
        self.journal._conn.commit()
        loaded = self.journal.load()
        self.assertEqual(len(loaded), 1)     # запись прочитана, снимок взят по умолчанию
