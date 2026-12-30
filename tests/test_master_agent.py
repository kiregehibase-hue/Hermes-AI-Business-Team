import json
import tempfile
import unittest
from pathlib import Path

from master.agent import MasterAgent
from master.config import ConfigurationError
from decimal import Decimal
from finance.analysis import FinancialPlan, FinancialScenario
from orchestration.task_engine import Task, TaskStatus


class MasterAgentTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        source_config = (
            Path(__file__).resolve().parents[1]
            / "config"
            / "business_team.json"
        )
        self.config_path = self.root / "business_team.json"
        self.config_path.write_bytes(source_config.read_bytes())
        self.database_path = self.root / "state" / "tasks.db"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_loads_all_configured_teams(self):
        with MasterAgent.load(
            self.config_path, self.database_path
        ) as master:
            self.assertEqual(len(master.registry), 7)
            self.assertEqual(
                len(master.status()["team_names"]), 7
            )

    def test_creates_persistent_database(self):
        master = MasterAgent.load(
            self.config_path, self.database_path
        )
        try:
            self.assertTrue(self.database_path.is_file())
            self.assertEqual(len(master.task_engine), 0)
        finally:
            master.close()

    def test_reopens_existing_database(self):
        first = MasterAgent.load(
            self.config_path, self.database_path
        )
        first.close()

        second = MasterAgent.load(
            self.config_path, self.database_path
        )
        try:
            self.assertEqual(len(second.task_engine), 0)
            self.assertEqual(len(second.registry), 7)
        finally:
            second.close()

    def test_status_reports_project_and_teams(self):
        with MasterAgent.load(
            self.config_path, self.database_path
        ) as master:
            status = master.status()
            self.assertEqual(
                status["project_name"],
                "Hermes AI Business Team Maker",
            )
            self.assertEqual(status["registered_teams"], 7)
            self.assertEqual(status["business_units"], 3)

    def test_status_reports_handler_availability(self):
        with MasterAgent.load(
            self.config_path, self.database_path
        ) as master:
            status = master.status()
            handlers = status["handler_registry"]

            self.assertEqual(handlers["total_teams"], 7)
            self.assertEqual(handlers["registered_teams"], ())
            self.assertEqual(len(handlers["unavailable_teams"]), 7)

            master.register_handler(
                "youtube_content",
                lambda task, context: "test result",
            )

            handlers = master.status()["handler_registry"]
            self.assertEqual(
                handlers["registered_teams"],
                ("youtube_content",),
            )
            self.assertEqual(len(handlers["unavailable_teams"]), 6)

    def test_unknown_team_handler_registration_is_rejected(self):
        with MasterAgent.load(
            self.config_path, self.database_path
        ) as master:
            with self.assertRaises(ValueError):
                master.register_handler(
                    "unknown_team",
                    lambda task, context: "unexpected",
                )

    def test_financial_ledger_transaction_survives_master_restart(self):
        first = MasterAgent.load(self.config_path, self.database_path)
        try:
            first.financial_ledger.record_actual(
                transaction_id="txn_restart_test",
                entry_type="revenue",
                amount="1250.00",
                currency="INR",
                occurred_at="2026-12-19T12:00:00+05:30",
                evidence_ref="receipt:test-001",
                source_id="integration-test",
                verified=True,
            )
        finally:
            first.close()

        second = MasterAgent.load(self.config_path, self.database_path)
        try:
            entry = second.financial_ledger.get("txn_restart_test")
            self.assertIsNotNone(entry)
            self.assertEqual(entry["evidence_ref"], "receipt:test-001")
            self.assertEqual(entry["source_id"], "integration-test")
            self.assertEqual(entry["verified"], 1)
        finally:
            second.close()
    def test_financial_reporting_through_master_agent(self):
        with MasterAgent.load(self.config_path, self.database_path) as master:
            transactions = (
                ("report_revenue", "revenue", "2000.00"),
                ("report_refund", "refund", "100.00"),
                ("report_expense", "expense", "400.00"),
            )

            for transaction_id, entry_type, amount in transactions:
                master.financial_ledger.record_actual(
                    transaction_id=transaction_id,
                    entry_type=entry_type,
                    amount=amount,
                    currency="INR",
                    occurred_at="2026-12-19T12:00:00+05:30",
                    evidence_ref=f"receipt:{transaction_id}",
                    source_id="reporting-integration-test",
                    verified=True,
                )

            summary = master.financial_ledger.summarize("INR")

            self.assertEqual(summary["gross_revenue"], 2000)
            self.assertEqual(summary["refunds"], 100)
            self.assertEqual(summary["net_revenue"], 1900)
            self.assertEqual(summary["expenses"], 400)
            self.assertEqual(summary["net_profit_or_loss"], 1500)
            self.assertTrue(summary["actual_transactions_only"])

    def test_spending_proposal_survives_master_restart(self):
        first = MasterAgent.load(self.config_path, self.database_path)
        try:
            task = Task(
                "master-spending-001",
                "Business equipment",
                "Test persistent spending integration",
                ("testing",),
            )
            task.status = TaskStatus.ASSIGNED
            task.assigned_agent = "test-agent"
            first.store.save(task)

            plan = FinancialPlan(
                currency="INR",
                initial_investment=Decimal("10000"),
                starting_cash=Decimal("50000"),
                scenarios=(
                    FinancialScenario("best", 30000, 5000, 5000),
                    FinancialScenario("expected", 20000, 5000, 5000),
                    FinancialScenario("worst", 5000, 5000, 2500),
                ),
            )

            proposal = first.spending_governance.create_proposal(
                task_id="master-spending-001",
                purpose="Purchase business equipment",
                target="vendor-001",
                amount=Decimal("10000"),
                currency="INR",
                financial_plan=plan,
            )
            proposal_id = proposal["proposal_id"]
            self.assertEqual(proposal["status"], "PENDING")
        finally:
            first.close()

        second = MasterAgent.load(self.config_path, self.database_path)
        try:
            restored = second.spending_governance.get_proposal(proposal_id)
            self.assertEqual(restored["status"], "PENDING")
            self.assertEqual(restored["task_id"], "master-spending-001")
            self.assertEqual(restored["target"], "vendor-001")
            self.assertEqual(restored["amount"], "10000")
        finally:
            second.close()

    def test_closed_master_rejects_status(self):
        master = MasterAgent.load(
            self.config_path, self.database_path
        )
        master.close()

        with self.assertRaises(RuntimeError):
            master.status()

    def test_invalid_config_does_not_create_database(self):
        data = json.loads(self.config_path.read_text(encoding="utf-8-sig"))
        data["approvals"]["spending"] = "optional"
        self.config_path.write_text(
            json.dumps(data), encoding="utf-8"
        )

        with self.assertRaises(ConfigurationError):
            MasterAgent.load(
                self.config_path, self.database_path
            )

        self.assertFalse(self.database_path.exists())


    def test_creates_team_in_arbitrary_industry(self):
        with MasterAgent.load(
            self.config_path, self.database_path
        ) as master:
            agent = master.create_team(
                "quantum_agriculture",
                "Quantum Agriculture Team",
                "Quantum computing / agriculture / experimental research",
                "Research and development across emerging technologies.",
            )

            self.assertEqual(agent.team, "quantum_agriculture")
            self.assertEqual(
                agent.capabilities,
                (
                    "task:execute",
                    "team:quantum_agriculture",
                ),
            )
            self.assertIn(
                "quantum_agriculture",
                master.status()["team_names"],
            )
            self.assertEqual(master.status()["registered_teams"], 8)
            self.assertEqual(master.status()["registered_agents"], 8)

    def test_dynamic_team_survives_restart(self):
        first = MasterAgent.load(
            self.config_path, self.database_path
        )
        first.create_team(
            "quantum_agriculture",
            "Quantum Agriculture Team",
            "Quantum computing / agriculture",
            "Persistence test.",
        )
        first.close()

        second = MasterAgent.load(
            self.config_path, self.database_path
        )
        try:
            self.assertIn(
                "quantum_agriculture",
                second.status()["team_names"],
            )
            agent = second.registry.get("quantum_agriculture")
            self.assertEqual(agent.team, "quantum_agriculture")
            self.assertIn(
                "team:quantum_agriculture",
                agent.capabilities,
            )
            self.assertFalse(second.status()["workers_running"])
        finally:
            second.close()

    def test_duplicate_dynamic_team_is_rejected(self):
        with MasterAgent.load(
            self.config_path, self.database_path
        ) as master:
            master.create_team(
                "quantum_agriculture",
                "Quantum Agriculture Team",
                "Agriculture technology",
                "First creation.",
            )
            with self.assertRaises(ValueError):
                master.create_team(
                    "quantum_agriculture",
                    "Duplicate Team",
                    "Any industry",
                    "Must be rejected.",
                )

    def test_invalid_dynamic_team_id_is_rejected(self):
        with MasterAgent.load(
            self.config_path, self.database_path
        ) as master:
            with self.assertRaises(ValueError):
                master.create_team(
                    "Invalid Team!",
                    "Invalid Team",
                    "Any industry",
                    "Must be rejected.",
                )


if __name__ == "__main__":
    unittest.main()
