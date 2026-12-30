import hashlib
import json
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from integrations import youtube_production as production
from integrations import youtube_quality_assurance as qa
from integrations.youtube_artwork import render_thumbnail


class FakeContext:
    def __init__(self, names, records):
        self.names, self.records, self.saved = names, records, []

    def workflow_stage_names(self):
        return self.names

    def workflow_stage_checkpoint(self, stage):
        return self.records.get(stage)

    def checkpoint(self, payload):
        self.saved.append(payload)


class YouTubeQualityAssuranceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.patch = patch.object(production, "PROJECT_ROOT", self.root)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.names = [*qa._CORE, "source_video_validation", "highlight_analysis",
                      "shorts_production", "quality_assurance"]
        self.records = {}
        self.workflow = "test-workflow"
        self.task = SimpleNamespace(task_id="qa-task", attempts=1)
        self.context = FakeContext(self.names, self.records)
        for stage in self.names[:-1]:
            kind, status = qa._KINDS[stage]
            payload = {"schema_version": 1, "kind": kind, "status": status,
                       "workflow": production.WORKFLOW, "workflow_id": self.workflow,
                       "task_id": stage + "-task", "stage": stage,
                       "publishing_performed": False, "external_actions_performed": []}
            if stage == "source_video_validation":
                ref = self.file(stage + ".mp4", b"source")
                payload.update(source_video_path=ref["path"], source_video_size_bytes=ref["size_bytes"],
                               source_video_sha256=ref["sha256"])
            elif stage == "seo":
                payload["artifact"] = self.file(stage + ".json", json.dumps({
                    "best_title": "Test title", "description": "Description", "tags": ["test"],
                    "keywords": [{"keyword": "test"}], "titles": ["Test title"], "scores": {}
                }).encode())
            elif stage == "shorts_production":
                short = self.file("short.mp4", b"short")
                track = self.file("short.score.wav", b"test score")
                stem = self.file("short.ducked.wav", b"test stem")
                record = {"version": "hermes-synthesis-1", "track": track["path"],
                          "license": {"license": "Original test fixture", "sha256": track["sha256"]},
                          "ducked_stem": stem["path"], "ducked_stem_sha256": stem["sha256"],
                          "output_sha256": short["sha256"],
                          "audio_qa": {"accepted": True, "full_decode": True}}
                short["music"] = self.file("short.mp4.music.json", json.dumps(record).encode())
                payload["artifact"] = self.file("shorts.json", json.dumps({
                    "kind": kind, "workflow_id": self.workflow, "task_id": payload["task_id"],
                    "publishing_performed": False, "external_actions_performed": [], "shorts": [short]
                }).encode())
            else:
                payload["artifact"] = self.file(stage + ".txt", stage.encode())
            self.records[stage] = {"task_id": payload["task_id"], "checkpoint_number": 1, "payload": payload}
        for target, task_key, hash_key, source in (
            ("script_analysis", "input_script_task_id", "input_script_sha256", "script"),
            ("script_revision", "input_script_task_id", "input_script_sha256", "script"),
            ("script_revision", "input_analysis_task_id", "input_analysis_sha256", "script_analysis"),
            ("script_reanalysis", "input_revision_task_id", "input_revision_sha256", "script_revision"),
            ("seo", "input_revision_task_id", "input_revision_sha256", "script_revision"),
            ("seo", "input_reanalysis_task_id", "input_reanalysis_sha256", "script_reanalysis"),
        ):
            self.records[target]["payload"][task_key] = self.records[source]["task_id"]
            self.records[target]["payload"][hash_key] = self.records[source]["payload"]["artifact"]["sha256"]

    def file(self, name, content):
        (self.root / name).write_bytes(content)
        return {"path": name, "size_bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}

    def test_verified_report_requires_human_review(self):
        result = qa.execute_quality_assurance(self.task, self.context, self.workflow)
        self.assertEqual(result["review_status"], "review_required")
        self.assertFalse(result["publishing_performed"])
        self.assertEqual(len(self.context.saved), 1)

    def test_tampered_artifact_is_rejected(self):
        (self.root / "short.mp4").write_bytes(b"changed")
        with self.assertRaises(production.YouTubeProductionError):
            qa.execute_quality_assurance(self.task, self.context, self.workflow)
        self.assertFalse(self.context.saved)

    def test_missing_and_cross_workflow_checkpoints_are_rejected(self):
        self.records["script"]["payload"]["workflow_id"] = "another"
        with self.assertRaises(production.YouTubeProductionError):
            qa.execute_quality_assurance(self.task, self.context, self.workflow)
        self.assertFalse(self.context.saved)

    def test_broken_lineage_is_rejected(self):
        self.records["seo"]["payload"]["input_revision_sha256"] = "0" * 64
        with self.assertRaises(production.YouTubeProductionError):
            qa.execute_quality_assurance(self.task, self.context, self.workflow)

    def test_path_escape_is_rejected(self):
        with self.assertRaises(production.YouTubeProductionError):
            qa._verify_artifact({"path": "../outside", "size_bytes": 1, "sha256": "0" * 64})

    def test_existing_report_is_preserved(self):
        result = qa.execute_quality_assurance(self.task, self.context, self.workflow)
        path = self.root / result["artifact"]["path"]
        original = path.read_bytes()
        with self.assertRaises(production.YouTubeProductionError):
            qa.execute_quality_assurance(self.task, self.context, self.workflow)
        self.assertEqual(path.read_bytes(), original)


class OriginalArtworkTests(unittest.TestCase):
    def test_png_is_deterministic_and_identity_bound(self):
        first, headline = render_thumbnail("A useful title", "identity-one")
        second, _ = render_thumbnail("A useful title", "identity-one")
        other, _ = render_thumbnail("A useful title", "identity-two")
        self.assertEqual(first, second)
        self.assertNotEqual(first, other)
        self.assertEqual(first[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack("!II", first[16:24]), (1280, 720))
        self.assertEqual(headline, "A USEFUL\nTITLE")

    def test_unsupported_title_fails_closed(self):
        with self.assertRaises(ValueError):
            render_thumbnail("世界", "identity")


if __name__ == "__main__":
    unittest.main()
