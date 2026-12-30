import hashlib
import tempfile
import unittest
from pathlib import Path

from integrations.youtube_project_adapter import YouTubeProjectAdapter


class YouTubeProjectAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

        (self.root / "scripts").mkdir()
        (self.root / "exports").mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def test_discovers_allowed_artifacts_and_hashes_content(self):
        content = b"sample video script"
        path = self.root / "scripts" / "sample.txt"
        path.write_bytes(content)

        artifacts = YouTubeProjectAdapter(self.root).scan()

        self.assertEqual(len(artifacts), 1)
        self.assertEqual(artifacts[0].relative_path, "scripts/sample.txt")
        self.assertEqual(
            artifacts[0].sha256,
            hashlib.sha256(content).hexdigest(),
        )
        self.assertEqual(artifacts[0].size_bytes, len(content))
        self.assertEqual(artifacts[0].category, "script")

    def test_ignores_files_outside_allowed_directories(self):
        (self.root / "logs").mkdir()
        (self.root / "logs" / "private.txt").write_text("ignore")

        self.assertEqual(YouTubeProjectAdapter(self.root).scan(), ())

    def test_excludes_sensitive_and_hidden_names(self):
        scripts = self.root / "scripts"
        (scripts / ".hidden.txt").write_text("hidden")
        (scripts / "oauth_credentials.json").write_text("secret")
        (scripts / "normal.txt").write_text("visible")

        artifacts = YouTubeProjectAdapter(self.root).scan()

        self.assertEqual(
            [item.relative_path for item in artifacts],
            ["scripts/normal.txt"],
        )

    def test_enforces_file_size_limit(self):
        (self.root / "scripts" / "large.txt").write_bytes(b"12345")

        with self.assertRaisesRegex(ValueError, "size limit"):
            YouTubeProjectAdapter(
                self.root,
                max_file_size_bytes=4,
            ).scan()

    def test_enforces_file_count_limit(self):
        scripts = self.root / "scripts"
        (scripts / "one.txt").write_text("one")
        (scripts / "two.txt").write_text("two")

        with self.assertRaisesRegex(RuntimeError, "Artifact limit"):
            YouTubeProjectAdapter(
                self.root,
                max_files=1,
            ).scan()

    def test_rejects_invalid_project_root(self):
        missing = self.root / "missing"

        with self.assertRaises((FileNotFoundError, ValueError)):
            YouTubeProjectAdapter(missing)

    def test_manifest_is_in_memory_and_json_serializable(self):
        import json

        (self.root / "scripts" / "sample.txt").write_text("sample")

        adapter = YouTubeProjectAdapter(self.root)
        manifest = adapter.build_manifest()

        encoded = json.dumps(manifest)

        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual(manifest["artifact_count"], 1)
        self.assertIn("scripts/sample.txt", encoded)
        self.assertFalse((self.root / "manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
