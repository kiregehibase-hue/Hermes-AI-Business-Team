import hashlib
from pathlib import Path
import tempfile
import unittest

from integrations.skill_catalog import SkillCatalog


class SkillCatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def write_skill(self, folder, content):
        skill_dir = self.root / folder
        skill_dir.mkdir(parents=True, exist_ok=True)
        path = skill_dir / "SKILL.md"
        path.write_text(content, encoding="utf-8")
        return path

    def test_discovers_basic_skill_metadata(self):
        path = self.write_skill(
            "research",
            "---\n"
            "name: market-research\n"
            "description: Conduct market research.\n"
            "license: MIT\n"
            "---\n"
            "# Research\n",
        )

        snapshot = SkillCatalog([self.root]).discover()

        self.assertEqual(len(snapshot.skills), 1)
        skill = snapshot.skills[0]
        self.assertEqual(skill.skill_id, "market-research")
        self.assertEqual(skill.license, "MIT")
        self.assertEqual(skill.path, path.resolve())
        self.assertTrue(skill.metadata_valid)

    def test_reads_nested_hermes_tags_and_related_skills(self):
        self.write_skill(
            "finance",
            "---\n"
            "name: 3-statement-model\n"
            "description: Build financial models.\n"
            "version: 1.0.0\n"
            "metadata:\n"
            "  hermes:\n"
            "    tags: [finance, modeling, cash-flow]\n"
            "    related_skills: [excel-author, dcf-model]\n"
            "---\n",
        )

        skill = SkillCatalog([self.root]).discover().skills[0]

        self.assertEqual(
            skill.tags, ("finance", "modeling", "cash-flow")
        )
        self.assertEqual(
            skill.related_skills, ("excel-author", "dcf-model")
        )

    def test_detects_duplicate_skill_ids(self):
        content = (
            "---\n"
            "name: shared-skill\n"
            "description: A shared skill.\n"
            "---\n"
        )
        self.write_skill("first", content)
        self.write_skill("second", content)

        snapshot = SkillCatalog([self.root]).discover()

        self.assertEqual(len(snapshot.skills), 2)
        self.assertEqual(len(snapshot.duplicates), 1)
        self.assertEqual(len(snapshot.duplicates["shared-skill"]), 2)

    def test_malformed_frontmatter_is_reported_without_crashing(self):
        self.write_skill(
            "broken",
            "name: missing-frontmatter\n"
            "description: Invalid metadata.\n",
        )

        snapshot = SkillCatalog([self.root]).discover()

        self.assertEqual(len(snapshot.skills), 0)
        self.assertEqual(len(snapshot.errors), 1)
        self.assertIn("Missing YAML frontmatter", snapshot.errors[0])

    def test_sha256_fingerprint_matches_file_contents(self):
        path = self.write_skill(
            "fingerprint",
            "---\n"
            "name: fingerprint-skill\n"
            "description: Hash test.\n"
            "---\n",
        )

        skill = SkillCatalog([self.root]).discover().skills[0]
        expected = hashlib.sha256(path.read_bytes()).hexdigest()

        self.assertEqual(skill.sha256, expected)

    def test_changed_content_produces_changed_fingerprint(self):
        path = self.write_skill(
            "changing",
            "---\n"
            "name: changing-skill\n"
            "description: Original.\n"
            "---\n",
        )

        first = SkillCatalog([self.root]).discover().skills[0]

        path.write_text(
            "---\n"
            "name: changing-skill\n"
            "description: Updated.\n"
            "---\n",
            encoding="utf-8",
        )

        second = SkillCatalog([self.root]).discover().skills[0]

        self.assertNotEqual(first.sha256, second.sha256)

    def test_missing_discovery_root_is_reported(self):
        missing = self.root / "missing"

        snapshot = SkillCatalog([missing]).discover()

        self.assertEqual(len(snapshot.skills), 0)
        self.assertEqual(len(snapshot.errors), 1)
        self.assertIn("Discovery root unavailable", snapshot.errors[0])

    def test_rejects_skill_path_outside_discovery_root(self):
        outside = self.root.parent / (
            self.root.name + "-outside"
        )
        outside.mkdir()
        path = outside / "SKILL.md"
        path.write_text(
            "---\n"
            "name: outside-skill\n"
            "description: Outside the root.\n"
            "---\n",
            encoding="utf-8",
        )

        try:
            with self.assertRaises(ValueError):
                SkillCatalog._record(path, self.root)
        finally:
            path.unlink()
            outside.rmdir()


    def test_local_skill_has_explicit_default_provenance(self):
        self.write_skill(
            "local",
            "---\nname: local-skill\ndescription: Local skill.\n---\n",
        )
        skill = SkillCatalog([self.root]).discover().skills[0]
        self.assertEqual(skill.source_kind, "local")
        self.assertIsNone(skill.source_uri)
        self.assertEqual(skill.provenance_status, "local_path")
        self.assertEqual(skill.trust_status, "unreviewed")
        self.assertTrue(skill.approval_required)

    def test_external_source_is_declared_but_unverified(self):
        self.write_skill(
            "nvidia",
            "---\nname: nvidia-skill\ndescription: NVIDIA skill.\n---\n",
        )
        skill = SkillCatalog(
            [self.root],
            source_kind="nvidia",
            source_uri=" https://github.com/NVIDIA/example ",
        ).discover().skills[0]
        self.assertEqual(skill.source_kind, "nvidia")
        self.assertEqual(
            skill.source_uri, "https://github.com/NVIDIA/example"
        )
        self.assertEqual(skill.provenance_status, "declared_unverified")
        self.assertEqual(skill.trust_status, "unreviewed")
        self.assertTrue(skill.approval_required)

    def test_hermes_source_remains_unverified_and_requires_approval(self):
        self.write_skill(
            "hermes",
            "---\nname: hermes-skill\ndescription: Hermes skill.\n---\n",
        )
        skill = SkillCatalog(
            [self.root], source_kind="hermes"
        ).discover().skills[0]

        self.assertEqual(skill.source_kind, "hermes")
        self.assertEqual(skill.provenance_status, "declared_unverified")
        self.assertEqual(skill.trust_status, "unreviewed")
        self.assertTrue(skill.approval_required)

    def test_reads_hermes_origin_homepage_and_upstream_skill(self):
        self.write_skill(
            "hermes-metadata",
            "---\n"
            "name: hermes-metadata-skill\n"
            "description: Skill with Hermes metadata.\n"
            "metadata:\n"
            "  origin: ECC\n"
            "  hermes:\n"
            "    homepage: https://github.com/NousResearch/hermes-agent\n"
            "    upstream_skill: https://github.com/example/upstream\n"
            "---\n",
        )
        skill = SkillCatalog(
            [self.root], source_kind="hermes"
        ).discover().skills[0]

        self.assertEqual(skill.origin, "ECC")
        self.assertEqual(
            skill.homepage,
            "https://github.com/NousResearch/hermes-agent",
        )
        self.assertEqual(
            skill.upstream_skill,
            "https://github.com/example/upstream",
        )
    def test_rejects_unsupported_source_kind(self):
        with self.assertRaises(ValueError):
            SkillCatalog([self.root], source_kind="unknown")


    def test_reads_inline_dependencies(self):
        self.write_skill(
            "inline",
            "---\n"
            "name: inline-deps\n"
            "description: Inline dependencies.\n"
            "dependencies: [requests, pydantic]\n"
            "license: MIT\n"
            "---\n",
        )
        skill = SkillCatalog([self.root]).discover().skills[0]
        self.assertEqual(skill.dependencies, ("requests", "pydantic"))
        self.assertTrue(skill.dependencies_declared)
        self.assertEqual(skill.license, "MIT")

    def test_reads_block_dependencies(self):
        self.write_skill(
            "block",
            "---\n"
            "name: block-deps\n"
            "description: Block dependencies.\n"
            "dependencies:\n"
            "  - requests\n"
            "  - pydantic\n"
            "---\n",
        )
        skill = SkillCatalog([self.root]).discover().skills[0]
        self.assertEqual(skill.dependencies, ("requests", "pydantic"))
        self.assertTrue(skill.dependencies_declared)

    def test_reads_nested_hermes_dependencies(self):
        self.write_skill(
            "nested",
            "---\n"
            "name: nested-deps\n"
            "description: Nested dependencies.\n"
            "metadata:\n"
            "  hermes:\n"
            "    dependencies: [requests, pydantic]\n"
            "---\n",
        )
        skill = SkillCatalog([self.root]).discover().skills[0]
        self.assertEqual(skill.dependencies, ("requests", "pydantic"))
        self.assertTrue(skill.dependencies_declared)

    def test_distinguishes_empty_from_undeclared_dependencies(self):
        self.write_skill(
            "empty",
            "---\n"
            "name: empty-deps\n"
            "description: Explicitly no dependencies.\n"
            "dependencies: []\n"
            "---\n",
        )
        self.write_skill(
            "missing",
            "---\n"
            "name: missing-deps\n"
            "description: No dependency declaration.\n"
            "---\n",
        )

        skills = {
            skill.skill_id: skill
            for skill in SkillCatalog([self.root]).discover().skills
        }
        self.assertEqual(skills["empty-deps"].dependencies, ())
        self.assertTrue(skills["empty-deps"].dependencies_declared)
        self.assertEqual(skills["missing-deps"].dependencies, ())
        self.assertFalse(skills["missing-deps"].dependencies_declared)


if __name__ == "__main__":
    unittest.main()
