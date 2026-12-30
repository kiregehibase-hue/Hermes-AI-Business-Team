import sqlite3
import tempfile
import unittest
from pathlib import Path
from decimal import Decimal

from finance.ledger import FinancialLedger


class FinancialLedgerTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "finance.db"
        self.connection = sqlite3.connect(self.database)
        self.connection.row_factory = sqlite3.Row
        self.ledger = FinancialLedger(self.connection)

    def tearDown(self):
        self.connection.close()
        self.temp_dir.cleanup()

    def record(self, transaction_id, entry_type, amount):
        return self.ledger.record_actual(
            transaction_id=transaction_id,
            entry_type=entry_type,
            amount=amount,
            currency="INR",
            occurred_at="2026-12-19T10:00:00+05:30",
            evidence_ref=f"receipt:{transaction_id}",
            source_id=f"source:{transaction_id}",
            verified=True,
        )

    def test_records_verified_revenue(self):
        row = self.record("rev-001", "revenue", "2500.50")

        self.assertEqual(row["amount"], "2500.50")
        self.assertEqual(row["entry_type"], "revenue")
        self.assertEqual(row["currency"], "INR")
        self.assertEqual(row["verified"], 1)
        self.assertEqual(row["evidence_ref"], "receipt:rev-001")

    def test_rejects_unverified_transaction(self):
        with self.assertRaises(ValueError):
            self.ledger.record_actual(
                "rev-002", "revenue", 100, "INR",
                "2026-12-19T10:00:00+05:30",
                "receipt:002", "source:002", False,
            )

    def test_rejects_missing_evidence(self):
        with self.assertRaises(ValueError):
            self.ledger.record_actual(
                "rev-003", "revenue", 100, "INR",
                "2026-12-19T10:00:00+05:30",
                "", "source:003", True,
            )

    def test_rejects_duplicate_transaction_id(self):
        self.record("rev-004", "revenue", 100)
        with self.assertRaises(ValueError):
            self.record("rev-004", "revenue", 200)

    def test_rejects_invalid_amounts(self):
        for amount in (0, -1, True, "NaN", "Infinity", "invalid"):
            with self.subTest(amount=amount):
                with self.assertRaises(ValueError):
                    self.record("bad-amount", "expense", amount)

    def test_rejects_invalid_entry_type(self):
        with self.assertRaises(ValueError):
            self.record("bad-type", "projection", 100)

    def test_requires_timezone_aware_timestamp(self):
        with self.assertRaises(ValueError):
            self.ledger.record_actual(
                "bad-date", "revenue", 100, "INR",
                "2026-12-19T10:00:00",
                "receipt:date", "source:date", True,
            )

    def test_summary_calculates_revenue_refunds_and_profit(self):
        self.record("rev-005", "revenue", 10000)
        self.record("exp-005", "expense", 3000)
        self.record("ref-005", "refund", 1000)

        summary = self.ledger.summarize("INR")

        self.assertEqual(summary["gross_revenue"], Decimal("10000"))
        self.assertEqual(summary["refunds"], Decimal("1000"))
        self.assertEqual(summary["net_revenue"], Decimal("9000"))
        self.assertEqual(summary["expenses"], Decimal("3000"))
        self.assertEqual(summary["net_profit_or_loss"], Decimal("6000"))
        self.assertTrue(summary["actual_transactions_only"])

    def test_update_is_blocked(self):
        self.record("rev-006", "revenue", 100)

        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                "UPDATE financial_transactions SET amount = '999' "
                "WHERE transaction_id = 'rev-006'"
            )

    def test_delete_is_blocked(self):
        self.record("rev-007", "revenue", 100)

        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                "DELETE FROM financial_transactions "
                "WHERE transaction_id = 'rev-007'"
            )

    def test_entry_survives_database_reopen(self):
        self.record("rev-008", "revenue", 750)
        self.connection.close()

        self.connection = sqlite3.connect(self.database)
        self.connection.row_factory = sqlite3.Row
        self.ledger = FinancialLedger(self.connection)

        row = self.ledger.get("rev-008")
        self.assertIsNotNone(row)
        self.assertEqual(row["amount"], "750")


if __name__ == "__main__":
    unittest.main()
