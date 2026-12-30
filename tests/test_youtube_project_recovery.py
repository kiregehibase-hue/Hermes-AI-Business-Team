import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from integrations.youtube_project_adapter import YouTubeProjectAdapter
from integrations.youtube_project_recovery import (
    build_youtube_project_recovery_handler,
)


class FakeContext:
    def __init__(self, manifest):
        self.saved = {"payload": {
            "schema_version": 1,
            "workflow": "youtube_project_recovery",
            "provenance": "recovered_from_artifacts",
            "manifest": manifest,
        }}
        self.report = None

    def latest_checkpoint(self):
        return self.saved

    def checkpoint(self, report):
        self.report = report


class YouTubeRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "script.txt").write_text(
            "original content", encoding="utf-8"
        )
        self.adapter = YouTubeProjectAdapter(self.root)
        self.manifest = self.adapter.build_manifest()
        self.task = SimpleNamespace(task_id="youtube-project-recovery")
        self.handler = build_youtube_project_recovery_handler(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def run_handler(self, manifest=None):
        context = FakeContext(manifest or self.manifest)
        self.handler(self.task, context)
        return context.report

    def test_unchanged_artifact_is_verified(self):
        report = self.run_handler()
        self.assertEqual(report["recovery_status"], "artifacts_verified")
        self.assertEqual(report["verified_count"], 1)
        self.assertEqual(report["problem_count"], 0)

    def test_changed_artifact_is_detected(self):
        (self.root / "scripts" / "script.txt").write_text(
            "changed content", encoding="utf-8"
        )
        report = self.run_handler()
        self.assertEqual(report["changed_count"], 1)

    def test_missing_artifact_is_detected(self):
        (self.root / "scripts" / "script.txt").unlink()
        report = self.run_handler()
        self.assertEqual(report["missing_count"], 1)

    def test_new_artifact_is_detected(self):
        (self.root / "scripts" / "new.txt").write_text(
            "new content", encoding="utf-8"
        )
        report = self.run_handler()
        self.assertEqual(report["added_count"], 1)

    def test_duplicate_manifest_path_is_rejected(self):
        manifest = dict(self.manifest)
        manifest["artifacts"] = (
            self.manifest["artifacts"] * 2
        )
        manifest["artifact_count"] = 2
        report = self.run_handler(manifest)
        self.assertEqual(
            report["recovery_status"],
            "verification_attention_required",
        )

    def test_production_actions_are_never_claimed(self):
        report = self.run_handler()
        self.assertEqual(report["production_stages_completed"], [])
        self.assertFalse(report["production_pipeline_executed"])
        self.assertFalse(report["publishing_performed"])


if __name__ == "__main__":
    unittest.main()
