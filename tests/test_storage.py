import tempfile
import unittest
from pathlib import Path

from birzhevoy_robot.storage import LocalStore


class LocalStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = LocalStore(Path(self.temp.name) / "terminal.sqlite3")

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_journal_roundtrip(self):
        self.store.record(
            "DEMO_ORDER",
            ticker="SBER",
            side="Покупка",
            quantity=10,
            price="286.4",
            status="Исполнена",
            details="Локальная симуляция",
        )
        row = self.store.journal()[0]
        self.assertEqual(row["ticker"], "SBER")
        self.assertEqual(row["quantity"], 10)
        self.assertEqual(row["status"], "Исполнена")

    def test_watchlist_roundtrip_and_deduplication(self):
        self.store.save_watchlist(["sber", "gazp", "SBER", "  "])
        self.assertEqual(self.store.load_watchlist(), ["SBER", "GAZP"])

    def test_instrument_metadata_roundtrip(self):
        rows = [
            {
                "ticker": "ROSN",
                "name": "Роснефть",
                "lot_size": 1,
                "class_code": "TQBR",
                "tick_size": "0.01",
            }
        ]
        self.store.save_instruments(rows)
        self.assertEqual(self.store.load_instruments(), rows)

    def test_database_schema_does_not_have_token_column(self):
        columns = {
            row["name"]
            for row in self.store._connection.execute("PRAGMA table_info(journal)")
        }
        self.assertFalse(any("token" in column.lower() for column in columns))
        pref_columns = {
            row["name"]
            for row in self.store._connection.execute("PRAGMA table_info(preferences)")
        }
        self.assertNotIn("token", pref_columns)


if __name__ == "__main__":
    unittest.main()
