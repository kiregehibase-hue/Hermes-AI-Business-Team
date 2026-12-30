import hashlib
import tempfile
import unittest
from pathlib import Path

from integrations.approved_skill_loader import (
    ApprovedSkillLoader,
    SkillLoadError,
)
from integrations.skill_catalog import SkillRecord


class FakeStore:
    def __init__(self):
        self.approvals = set()

    def approve_skill(self, skill_id, sha256, approved_by,
                      source_kind="local", source_uri=None):
        self.approvals.add((skill_id, sha256, source_kind, source_uri or ""))

    def revoke_skill_approval(self, skill_id, sha256, revoked_by,
                              source_kind="local", source_uri=None):
        self.approvals.discard(
            (skill_id, sha256, source_kind, source_uri or "")
        )

    def is_skill_approved(self, skill_id, sha256,
                          source_kind="local", source_uri=None):
        return (skill_id, sha256, source_kind, source_uri or "") in self.approvals


class ApprovedSkillLoaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.path = self.root / "SKILL.md"
        self.content = (
            "---\n"
            "name: Market Research\n"
            "description: Research markets\n"
            "---\n"
            "Research the target market carefully.\n"
        ).encode("utf-8")
        self.path.write_bytes(self.content)
        self.store = FakeStore()
        self.loader = ApprovedSkillLoader(self.store)
        self.skill = SkillRecord(
            skill_id="market-research",
            name="Market Research",
            description="Research markets",
            path=str(self.path),
            source_root=str(self.root),
            sha256=hashlib.sha256(self.content).hexdigest(),
        )

    def tearDown(self):
        self.temp.cleanup()

    def approve(self):
        self.store.approve_skill(
            self.skill.skill_id,
            self.skill.sha256,
            "test-approver",
            source_kind=self.skill.source_kind,
            source_uri=self.skill.source_uri,
        )

    def test_unapproved_skill_is_rejected(self):
        with self.assertRaises(SkillLoadError):
            self.loader.load(self.skill)

    def test_exact_approved_skill_loads(self):
        self.approve()
        loaded = self.loader.load(self.skill)
        self.assertEqual(loaded.skill_id, self.skill.skill_id)
        self.assertEqual(loaded.instructions, self.content.decode("utf-8"))

    def test_changed_file_is_rejected(self):
        self.approve()
        self.path.write_text("Changed instructions", encoding="utf-8")
        with self.assertRaises(SkillLoadError):
            self.loader.load(self.skill)

    def test_path_outside_root_is_rejected(self):
        self.approve()
        outside = self.root.parent / (self.root.name + "-outside.md")
        try:
            outside.write_text("outside", encoding="utf-8")
            escaped = SkillRecord(
                skill_id=self.skill.skill_id,
                name=self.skill.name,
                description=self.skill.description,
                path=str(outside),
                source_root=str(self.root),
                sha256=hashlib.sha256(b"outside").hexdigest(),
            )
            with self.assertRaises(SkillLoadError):
                self.loader.load(escaped)
        finally:
            outside.unlink(missing_ok=True)

    def test_missing_file_is_rejected(self):
        self.approve()
        self.path.unlink()
        with self.assertRaises(SkillLoadError):
            self.loader.load(self.skill)

    def test_invalid_utf8_is_rejected(self):
        self.path.write_bytes(b"\xff\xfe")
        invalid = SkillRecord(
            skill_id=self.skill.skill_id,
            name=self.skill.name,
            description=self.skill.description,
            path=str(self.path),
            source_root=str(self.root),
            sha256=hashlib.sha256(b"\xff\xfe").hexdigest(),
        )
        self.store.approve_skill(
            invalid.skill_id, invalid.sha256, "test-approver"
        )
        with self.assertRaises(SkillLoadError):
            self.loader.load(invalid)

    def test_revoked_approval_is_rejected(self):
        self.approve()
        self.store.revoke_skill_approval(
            self.skill.skill_id, self.skill.sha256, "test-revoker"
        )
        with self.assertRaises(SkillLoadError):
            self.loader.load(self.skill)

    def test_load_many_returns_approved_skills(self):
        self.approve()
        loaded = self.loader.load_many((self.skill,))
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].skill_id, self.skill.skill_id)

    def test_load_many_rejects_duplicate_ids(self):
        self.approve()
        with self.assertRaises(SkillLoadError):
            self.loader.load_many((self.skill, self.skill))

    def test_load_many_does_not_return_partial_results(self):
        with self.assertRaises(SkillLoadError):
            self.loader.load_many((self.skill,))


if __name__ == "__main__":
    unittest.main()
