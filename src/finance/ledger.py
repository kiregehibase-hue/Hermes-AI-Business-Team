import sqlite3
from datetime import datetime
from decimal import Decimal, InvalidOperation


_ENTRY_TYPES = {"revenue", "expense", "refund"}


def _required_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must not be empty")
    return value.strip()


def _positive_amount(value):
    if isinstance(value, bool):
        raise ValueError("Amount must be positive")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Amount must be a valid decimal") from None
    if not amount.is_finite() or amount <= 0:
        raise ValueError("Amount must be positive and finite")
    return amount


class FinancialLedger:
    """Append-only ledger for verified actual financial transactions."""

    def __init__(self, connection):
        if not isinstance(connection, sqlite3.Connection):
            raise TypeError("An existing SQLite connection is required")

        self._connection = connection
        self._initialize()

    def _initialize(self):
        with self._connection:
            self._connection.execute("""
                CREATE TABLE IF NOT EXISTS financial_transactions (
                    transaction_id TEXT PRIMARY KEY,
                    entry_type TEXT NOT NULL
                        CHECK(entry_type IN ('revenue', 'expense', 'refund')),
                    amount TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    evidence_ref TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    verified INTEGER NOT NULL CHECK(verified = 1),
                    recorded_at TEXT NOT NULL
                )
            """)

            self._connection.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_financial_transactions_date
                ON financial_transactions(currency, occurred_at)
            """)

            self._connection.execute("""
                CREATE TRIGGER IF NOT EXISTS financial_transactions_no_update
                BEFORE UPDATE ON financial_transactions
                BEGIN
                    SELECT RAISE(ABORT, 'Financial ledger is append-only');
                END
            """)

            self._connection.execute("""
                CREATE TRIGGER IF NOT EXISTS financial_transactions_no_delete
                BEFORE DELETE ON financial_transactions
                BEGIN
                    SELECT RAISE(ABORT, 'Financial ledger is append-only');
                END
            """)

    def record_actual(
        self,
        transaction_id,
        entry_type,
        amount,
        currency,
        occurred_at,
        evidence_ref,
        source_id,
        verified,
        notes="",
    ):
        transaction_id = _required_text(transaction_id, "Transaction ID")
        entry_type = _required_text(entry_type, "Entry type").lower()
        currency = _required_text(currency, "Currency").upper()
        evidence_ref = _required_text(evidence_ref, "Evidence reference")
        source_id = _required_text(source_id, "Source ID")

        if entry_type not in _ENTRY_TYPES:
            raise ValueError("Unsupported financial entry type")

        if len(currency) != 3 or not currency.isalpha():
            raise ValueError("Currency must be a three-letter code")

        if verified is not True:
            raise ValueError("Only verified actual transactions may be recorded")

        amount = _positive_amount(amount)

        if not isinstance(occurred_at, str):
            raise ValueError("Transaction date must be an ISO timestamp")

        try:
            parsed_date = datetime.fromisoformat(occurred_at)
        except ValueError:
            raise ValueError("Transaction date must be a valid ISO timestamp") from None

        if parsed_date.tzinfo is None or parsed_date.utcoffset() is None:
            raise ValueError("Transaction date must include a timezone")

        occurred_at = parsed_date.isoformat()
        recorded_at = datetime.now().astimezone().isoformat()

        try:
            with self._connection:
                self._connection.execute("""
                    INSERT INTO financial_transactions (
                        transaction_id, entry_type, amount, currency,
                        occurred_at, evidence_ref, source_id, notes,
                        verified, recorded_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """, (
                    transaction_id,
                    entry_type,
                    str(amount),
                    currency,
                    occurred_at,
                    evidence_ref,
                    source_id,
                    str(notes),
                    recorded_at,
                ))
        except sqlite3.IntegrityError as exc:
            if "UNIQUE constraint failed" in str(exc):
                raise ValueError("Transaction ID already exists") from None
            raise

        return self.get(transaction_id)

    def get(self, transaction_id):
        transaction_id = _required_text(transaction_id, "Transaction ID")
        row = self._connection.execute("""
            SELECT * FROM financial_transactions
            WHERE transaction_id = ?
        """, (transaction_id,)).fetchone()

        if row is None:
            return None

        return dict(row)

    def list_entries(self, currency=None):
        if currency is None:
            rows = self._connection.execute("""
                SELECT * FROM financial_transactions
                ORDER BY occurred_at, transaction_id
            """).fetchall()
        else:
            currency = _required_text(currency, "Currency").upper()
            rows = self._connection.execute("""
                SELECT * FROM financial_transactions
                WHERE currency = ?
                ORDER BY occurred_at, transaction_id
            """, (currency,)).fetchall()

        return tuple(dict(row) for row in rows)

    def summarize(self, currency):
        currency = _required_text(currency, "Currency").upper()
        if len(currency) != 3 or not currency.isalpha():
            raise ValueError("Currency must be a three-letter code")

        totals = {
            "revenue": Decimal("0"),
            "expenses": Decimal("0"),
            "refunds": Decimal("0"),
        }

        for row in self.list_entries(currency):
            key = {"expense": "expenses", "refund": "refunds"}.get(row["entry_type"], row["entry_type"])
            totals[key] += Decimal(row["amount"])

        net_revenue = totals["revenue"] - totals["refunds"]
        net_profit_or_loss = net_revenue - totals["expenses"]

        return {
            "currency": currency,
            "gross_revenue": totals["revenue"],
            "refunds": totals["refunds"],
            "net_revenue": net_revenue,
            "expenses": totals["expenses"],
            "net_profit_or_loss": net_profit_or_loss,
            "actual_transactions_only": True,
        }


