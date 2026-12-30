import json
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal

from finance.spending_governance import (
    SpendingGovernance,
    ProposalStatus,
)


class PersistentSpendingGovernance:
    """Persist assessed spending proposals and explicit decisions."""

    def __init__(self, store):
        if not hasattr(store, "_connection"):
            raise TypeError("store must provide a SQLite connection")

        self._store = store
        self._connection = store._connection
        self._initialize()

    def _initialize(self):
        self._connection.execute("""
            CREATE TABLE IF NOT EXISTS spending_proposals (
                proposal_id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                purpose TEXT NOT NULL,
                target TEXT NOT NULL,
                amount TEXT NOT NULL,
                currency TEXT NOT NULL,
                financial_plan_json TEXT NOT NULL,
                projections_json TEXT NOT NULL,
                cash_shortfalls_json TEXT NOT NULL,
                status TEXT NOT NULL CHECK (
                    status IN (
                        'PENDING', 'APPROVED', 'REJECTED',
                        'EXECUTION_AUTHORIZED', 'COMPLETED'
                    )
                ),
                decided_by TEXT,
                decision_reason TEXT,
                approval_id TEXT,
                completion_evidence_ref TEXT,
                completion_transaction_id TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (task_id) REFERENCES tasks(task_id)
                    ON DELETE CASCADE
            )
        """)
        columns = {
            row["name"]
            for row in self._connection.execute(
                "PRAGMA table_info(spending_proposals)"
            ).fetchall()
        }
        if "completion_transaction_id" not in columns:
            self._connection.execute("""
                ALTER TABLE spending_proposals
                ADD COLUMN completion_transaction_id TEXT
            """)

        self._connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_spending_proposals_task
            ON spending_proposals(task_id)
        """)
        self._connection.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS
            idx_spending_proposals_completion_transaction
            ON spending_proposals(completion_transaction_id)
            WHERE completion_transaction_id IS NOT NULL
        """)
        self._connection.commit()

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat(
            timespec="microseconds"
        )

    @staticmethod
    def _required_text(value, field):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be a non-empty string")
        return value.strip()

    def create_proposal(
        self,
        task_id,
        purpose,
        target,
        amount,
        currency,
        financial_plan,
    ):
        assessment = SpendingGovernance().create_proposal(
            task_id=task_id,
            purpose=purpose,
            target=target,
            amount=amount,
            currency=currency,
            financial_plan=financial_plan,
        )
        proposal = assessment.proposal
        now = self._now()

        values = (
            proposal.proposal_id,
            proposal.task_id,
            proposal.purpose,
            proposal.target,
            str(proposal.amount),
            proposal.currency,
            json.dumps(
                asdict(proposal.financial_plan),
                default=str,
                allow_nan=False,
                sort_keys=True,
            ),
            json.dumps(
                assessment.projections,
                default=str,
                allow_nan=False,
                sort_keys=True,
            ),
            json.dumps(assessment.cash_shortfall_scenarios),
            ProposalStatus.PENDING.value,
            now,
            now,
        )

        self._connection.execute("BEGIN IMMEDIATE")
        try:
            self._connection.execute("""
                INSERT INTO spending_proposals (
                    proposal_id, task_id, purpose, target, amount,
                    currency, financial_plan_json, projections_json,
                    cash_shortfalls_json, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, values)
            self._connection.commit()
        except Exception:
            self._connection.rollback()
            raise

        return self.get_proposal(proposal.proposal_id)

    def get_proposal(self, proposal_id):
        proposal_id = self._required_text(proposal_id, "proposal_id")
        row = self._connection.execute("""
            SELECT * FROM spending_proposals WHERE proposal_id = ?
        """, (proposal_id,)).fetchone()

        if row is None:
            raise KeyError(f"Spending proposal not found: {proposal_id}")

        result = dict(row)
        result["financial_plan"] = json.loads(
            result.pop("financial_plan_json")
        )
        result["projections"] = json.loads(
            result.pop("projections_json")
        )
        result["cash_shortfalls"] = json.loads(
            result.pop("cash_shortfalls_json")
        )
        return result

    def _decide(self, proposal_id, decided_by, status, reason=None):
        proposal_id = self._required_text(proposal_id, "proposal_id")
        decided_by = self._required_text(decided_by, "decided_by")

        if reason is not None:
            reason = self._required_text(reason, "reason")

        if status == ProposalStatus.REJECTED.value and reason is None:
            raise ValueError("A rejection reason is required")

        self._connection.execute("BEGIN IMMEDIATE")
        try:
            cursor = self._connection.execute("""
                UPDATE spending_proposals
                SET status = ?, decided_by = ?, decision_reason = ?,
                    updated_at = ?
                WHERE proposal_id = ? AND status = 'PENDING'
            """, (status, decided_by, reason, self._now(), proposal_id))

            if cursor.rowcount != 1:
                exists = self._connection.execute("""
                    SELECT status FROM spending_proposals
                    WHERE proposal_id = ?
                """, (proposal_id,)).fetchone()

                if exists is None:
                    raise KeyError(
                        f"Spending proposal not found: {proposal_id}"
                    )
                raise ValueError(
                    f"Proposal cannot be decided from status "
                    f"{exists['status']}"
                )

            self._connection.commit()
        except Exception:
            self._connection.rollback()
            raise

        return self.get_proposal(proposal_id)

    def approve_proposal(self, proposal_id, approved_by, reason=None):
        return self._decide(
            proposal_id,
            approved_by,
            ProposalStatus.APPROVED.value,
            reason,
        )

    def reject_proposal(self, proposal_id, rejected_by, reason):
        return self._decide(
            proposal_id,
            rejected_by,
            ProposalStatus.REJECTED.value,
            reason,
        )

    def _approval_payload(self, proposal):
        import hashlib

        plan = proposal["financial_plan"]
        canonical_plan = json.dumps(
            plan,
            allow_nan=False,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        plan_digest = hashlib.sha256(
            canonical_plan.encode("utf-8")
        ).hexdigest()

        return {
            "proposal_id": proposal["proposal_id"],
            "purpose": proposal["purpose"],
            "amount": proposal["amount"],
            "currency": proposal["currency"],
            "financial_plan_sha256": plan_digest,
        }

    def issue_execution_approval(self, proposal_id, ttl_seconds=900):
        proposal_id = self._required_text(proposal_id, "proposal_id")
        proposal = self.get_proposal(proposal_id)

        if proposal["status"] != ProposalStatus.APPROVED.value:
            raise ValueError(
                "Only an explicitly approved proposal can receive "
                "execution authorization"
            )

        if (
            isinstance(ttl_seconds, bool)
            or not isinstance(ttl_seconds, int)
            or ttl_seconds <= 0
        ):
            raise ValueError("ttl_seconds must be a positive integer")

        payload = self._approval_payload(proposal)
        payload_hash = self._store._approval_payload_hash(payload)
        now = self._now()

        if proposal["approval_id"]:
            existing = self._connection.execute(
                """
                SELECT approval_id, consumed_at, expires_at
                FROM action_approvals
                WHERE approval_id = ?
                  AND task_id = ?
                  AND action_type = 'spend'
                  AND target = ?
                  AND payload_sha256 = ?
                """,
                (
                    proposal["approval_id"],
                    proposal["task_id"],
                    proposal["target"],
                    payload_hash,
                ),
            ).fetchone()

            if existing is None:
                raise ValueError(
                    "Linked execution approval is missing or does not "
                    "match this proposal"
                )

            if existing["consumed_at"] is not None:
                raise ValueError("Execution approval has already been consumed")

            if existing["expires_at"] <= now:
                raise ValueError("Execution approval has expired")

            return existing["approval_id"]

        existing = self._connection.execute(
            """
            SELECT approval_id, consumed_at, expires_at
            FROM action_approvals
            WHERE task_id = ?
              AND action_type = 'spend'
              AND target = ?
              AND payload_sha256 = ?
              AND approved_by = ?
            ORDER BY approved_at DESC
            """,
            (
                proposal["task_id"],
                proposal["target"],
                payload_hash,
                proposal["decided_by"],
            ),
        ).fetchall()

        reusable = [
            row for row in existing
            if row["consumed_at"] is None and row["expires_at"] > now
        ]

        if reusable:
            approval_id = reusable[0]["approval_id"]
        elif existing:
            raise ValueError(
                "A matching execution approval exists but is expired "
                "or consumed; a new explicit approval is required"
            )
        else:
            approval_id = self._store.create_action_approval(
                task_id=proposal["task_id"],
                action_type="spend",
                target=proposal["target"],
                payload=payload,
                approved_by=proposal["decided_by"],
                ttl_seconds=ttl_seconds,
            )

        self._connection.execute("BEGIN IMMEDIATE")
        try:
            cursor = self._connection.execute(
                """
                UPDATE spending_proposals
                SET approval_id = ?, updated_at = ?
                WHERE proposal_id = ?
                  AND status = 'APPROVED'
                  AND approval_id IS NULL
                """,
                (approval_id, self._now(), proposal_id),
            )

            if cursor.rowcount != 1:
                current = self.get_proposal(proposal_id)
                if current["approval_id"] != approval_id:
                    raise ValueError(
                        "Proposal changed while execution approval "
                        "was being linked"
                    )

            self._connection.commit()
        except Exception:
            self._connection.rollback()
            raise

        return approval_id


    def authorize_proposal(self, worker_context, proposal_id):
        proposal_id = self._required_text(proposal_id, "proposal_id")
        proposal = self.get_proposal(proposal_id)

        if proposal["status"] != ProposalStatus.APPROVED.value:
            raise ValueError(
                "Proposal must be approved and not previously authorized"
            )

        if not proposal["approval_id"]:
            raise ValueError("Proposal has no execution approval")

        if worker_context.task_id != proposal["task_id"]:
            raise ValueError("Worker task does not match spending proposal")

        payload = self._approval_payload(proposal)

        authorized = worker_context.authorize_action(
            proposal["approval_id"],
            "spend",
            proposal["target"],
            payload,
        )

        if authorized is not True:
            raise ValueError("Worker authorization was not granted")

        self._connection.execute("BEGIN IMMEDIATE")
        try:
            cursor = self._connection.execute(
                """
                UPDATE spending_proposals
                SET status = 'EXECUTION_AUTHORIZED',
                    updated_at = ?
                WHERE proposal_id = ?
                  AND status = 'APPROVED'
                  AND approval_id = ?
                """,
                (
                    self._now(),
                    proposal_id,
                    proposal["approval_id"],
                ),
            )

            if cursor.rowcount != 1:
                raise ValueError(
                    "Proposal state changed after approval consumption"
                )

            self._connection.commit()
        except Exception:
            self._connection.rollback()
            raise

        return True

    def reconcile_proposal_authorization(self, proposal_id):
        proposal_id = self._required_text(proposal_id, "proposal_id")
        proposal = self.get_proposal(proposal_id)

        if proposal["status"] not in (
            ProposalStatus.APPROVED.value,
            "EXECUTION_AUTHORIZED",
        ):
            raise ValueError(
                "Only an approved proposal can be reconciled"
            )

        approval_id = proposal["approval_id"]
        if not approval_id:
            raise ValueError("Proposal has no linked execution approval")

        payload = self._approval_payload(proposal)
        payload_hash = self._store._approval_payload_hash(payload)

        approval = self._connection.execute(
            """
            SELECT approval_id, task_id, action_type, target,
                   payload_sha256, consumed_at
            FROM action_approvals
            WHERE approval_id = ?
            """,
            (approval_id,),
        ).fetchone()

        if approval is None:
            raise ValueError("Linked execution approval does not exist")

        if (
            approval["task_id"] != proposal["task_id"]
            or approval["action_type"] != "spend"
            or approval["target"] != proposal["target"]
            or approval["payload_sha256"] != payload_hash
        ):
            raise ValueError(
                "Consumed approval does not match this proposal"
            )

        if approval["consumed_at"] is None:
            raise ValueError("Execution approval has not been consumed")

        event = self._connection.execute(
            """
            SELECT event_id
            FROM action_approval_events
            WHERE approval_id = ?
              AND task_id = ?
              AND action_type = 'spend'
              AND decision = 'CONSUMED'
            LIMIT 1
            """,
            (approval_id, proposal["task_id"]),
        ).fetchone()

        if event is None:
            raise ValueError(
                "No matching CONSUMED audit event exists"
            )

        if proposal["status"] == "EXECUTION_AUTHORIZED":
            return proposal

        self._connection.execute("BEGIN IMMEDIATE")
        try:
            cursor = self._connection.execute(
                """
                UPDATE spending_proposals
                SET status = 'EXECUTION_AUTHORIZED',
                    updated_at = ?
                WHERE proposal_id = ?
                  AND status = 'APPROVED'
                  AND approval_id = ?
                """,
                (self._now(), proposal_id, approval_id),
            )

            if cursor.rowcount != 1:
                raise ValueError(
                    "Proposal changed during authorization reconciliation"
                )

            self._connection.commit()
        except Exception:
            self._connection.rollback()
            raise

        return self.get_proposal(proposal_id)

    def complete_proposal(self, proposal_id, transaction_id):
        """Complete an authorized proposal using one matching ledger expense."""
        proposal_id = self._required_text(proposal_id, "proposal_id")
        transaction_id = self._required_text(
            transaction_id, "transaction_id"
        )

        self._connection.execute("BEGIN IMMEDIATE")
        try:
            proposal_row = self._connection.execute(
                """
                SELECT * FROM spending_proposals
                WHERE proposal_id = ?
                """,
                (proposal_id,),
            ).fetchone()

            if proposal_row is None:
                raise KeyError(
                    f"Spending proposal not found: {proposal_id}"
                )

            proposal = dict(proposal_row)

            if proposal["status"] == "COMPLETED":
                if proposal["completion_transaction_id"] == transaction_id:
                    self._connection.commit()
                    return self.get_proposal(proposal_id)
                raise ValueError(
                    "Completed proposal cannot be linked to another transaction"
                )

            if proposal["status"] != "EXECUTION_AUTHORIZED":
                raise ValueError(
                    "Only an execution-authorized proposal can be completed"
                )

            transaction = self._connection.execute(
                """
                SELECT transaction_id, entry_type, amount, currency,
                       evidence_ref, source_id, verified
                FROM financial_transactions
                WHERE transaction_id = ?
                """,
                (transaction_id,),
            ).fetchone()

            if transaction is None:
                raise ValueError("Financial ledger transaction does not exist")

            if transaction["entry_type"] != "expense":
                raise ValueError("Completion requires an expense transaction")

            if transaction["currency"] != proposal["currency"]:
                raise ValueError("Expense currency does not match proposal")

            if transaction["source_id"] != proposal_id:
                raise ValueError(
                    "Expense source ID does not match spending proposal"
                )

            if transaction["verified"] != 1:
                raise ValueError("Expense is not marked as verified")

            evidence_ref = self._required_text(
                transaction["evidence_ref"], "ledger evidence reference"
            )

            try:
                actual_amount = Decimal(transaction["amount"])
                approved_amount = Decimal(proposal["amount"])
            except Exception:
                raise ValueError("Invalid ledger or approved amount") from None

            if (
                not actual_amount.is_finite()
                or actual_amount <= 0
                or not approved_amount.is_finite()
                or approved_amount <= 0
            ):
                raise ValueError("Expense and approved amounts must be positive")

            if actual_amount > approved_amount:
                raise ValueError(
                    "Actual expense exceeds the approved spending amount"
                )

            already_linked = self._connection.execute(
                """
                SELECT proposal_id
                FROM spending_proposals
                WHERE completion_transaction_id = ?
                """,
                (transaction_id,),
            ).fetchone()

            if already_linked is not None:
                raise ValueError(
                    "Ledger transaction is already linked to another proposal"
                )

            cursor = self._connection.execute(
                """
                UPDATE spending_proposals
                SET status = 'COMPLETED',
                    completion_transaction_id = ?,
                    completion_evidence_ref = ?,
                    updated_at = ?
                WHERE proposal_id = ?
                  AND status = 'EXECUTION_AUTHORIZED'
                  AND completion_transaction_id IS NULL
                """,
                (
                    transaction_id,
                    evidence_ref,
                    self._now(),
                    proposal_id,
                ),
            )

            if cursor.rowcount != 1:
                raise ValueError("Proposal changed during completion")

            self._connection.commit()
        except Exception:
            self._connection.rollback()
            raise

        return self.get_proposal(proposal_id)

