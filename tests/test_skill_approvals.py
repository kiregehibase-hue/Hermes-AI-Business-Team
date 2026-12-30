import tempfile
import unittest
from pathlib import Path

from orchestration.task_store import TaskStore


class SkillApprovalTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "skills.db"
        self.store = TaskStore(self.database)
        self.skill_id = "market-research"
        self.sha256 = "a" * 64

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def approve(self, **overrides):
        args = {
            "skill_id": self.skill_id,
            "sha256": self.sha256,
            "approved_by": "test-approver",
        }
        args.update(overrides)
        return self.store.approve_skill(**args)

    def test_skill_is_unapproved_by_default(self):
        self.assertFalse(
            self.store.is_skill_approved(self.skill_id, self.sha256)
        )

    def test_exact_skill_version_can_be_approved(self):
        self.assertTrue(self.approve())
        self.assertTrue(
            self.store.is_skill_approved(self.skill_id, self.sha256)
        )

    def test_changed_hash_requires_separate_approval(self):
        self.approve()
        self.assertFalse(
            self.store.is_skill_approved(self.skill_id, "b" * 64)
        )

    def test_source_mismatch_is_not_approved(self):
        self.approve(source_kind="nvidia", source_uri="https://github.com/example/skill")
        self.assertFalse(
            self.store.is_skill_approved(
                self.skill_id,
                self.sha256,
                source_kind="local",
            )
        )
        self.assertTrue(
            self.store.is_skill_approved(
                self.skill_id,
                self.sha256,
                source_kind="nvidia",
                source_uri="https://github.com/example/skill",
            )
        )

    def test_approval_can_be_revoked(self):
        self.approve()
        self.assertTrue(
            self.store.revoke_skill_approval(
                self.skill_id, self.sha256, "test-revoker"
            )
        )
        self.assertFalse(
            self.store.is_skill_approved(self.skill_id, self.sha256)
        )

    def test_revoking_missing_or_already_revoked_approval_returns_false(self):
        self.assertFalse(
            self.store.revoke_skill_approval(
                self.skill_id, self.sha256, "test-revoker"
            )
        )
        self.approve()
        self.assertTrue(
            self.store.revoke_skill_approval(
                self.skill_id, self.sha256, "test-revoker"
            )
        )
        self.assertFalse(
            self.store.revoke_skill_approval(
                self.skill_id, self.sha256, "test-revoker"
            )
        )

    def test_reapproval_reactivates_exact_version(self):
        self.approve()
        self.store.revoke_skill_approval(
            self.skill_id, self.sha256, "test-revoker"
        )
        self.assertTrue(self.approve(approved_by="second-approver"))
        self.assertTrue(
            self.store.is_skill_approved(self.skill_id, self.sha256)
        )

    def test_approval_survives_store_reopen(self):
        self.approve()
        self.store.close()
        self.store = TaskStore(self.database)
        self.assertTrue(
            self.store.is_skill_approved(self.skill_id, self.sha256)
        )

    def test_invalid_hash_is_rejected(self):
        with self.assertRaises(ValueError):
            self.approve(sha256="not-a-hash")

    def test_invalid_source_kind_is_rejected(self):
        with self.assertRaises(ValueError):
            self.approve(source_kind="unknown")

    def test_empty_approver_is_rejected(self):
        with self.assertRaises(ValueError):
            self.approve(approved_by=" ")

    def test_approval_events_are_audited(self):
        self.approve()
        self.store.revoke_skill_approval(
            self.skill_id, self.sha256, "test-revoker"
        )
        rows = self.store._connection.execute(
            """
            SELECT decision, actor
            FROM skill_approval_events
            WHERE skill_id = ?
            ORDER BY event_id
            """,
            (self.skill_id,),
        ).fetchall()
        self.assertEqual(
            [(row["decision"], row["actor"]) for row in rows],
            [
                ("APPROVED", "test-approver"),
                ("REVOKED", "test-revoker"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
