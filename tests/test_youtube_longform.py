import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from integrations import youtube_longform as longform
from integrations import youtube_production as production


WORKFLOW_ID = "youtube-production-test"


class FakeContext:
    def __init__(self, request):
        self.request = request
        self.checkpoint_called = False
        self.checkpoint_payload = None

    def workflow_request_payload(self):
        return self.request

    def checkpoint(self, payload):
        self.checkpoint_called = True
        self.checkpoint_payload = payload


class YouTubeLongformTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.home = self.base / "home"
        self.maker_root = self.base / "maker"
        self.project = (
            self.home / "HermesResearch" / "youtube-viral-bot"
        )
        self.final_dir = self.project / "exports" / "final"
        self.final_dir.mkdir(parents=True)
        self.maker_root.mkdir()

        self.video = self.final_dir / "existing.mp4"
        self.video.write_bytes(b"temporary-video-fixture")

        self.subtitle = self.final_dir / "existing.srt"
        self.subtitle.write_text(
            "1\n"
            "00:00:00,000 --> 00:00:02,000\n"
            "Hello there.\n\n"
            "2\n"
            "00:00:02,100 --> 00:00:03,000\n"
            "This caption is deliberately much too fast to read.\n",
            encoding="utf-8",
        )

        self.video_hash = hashlib.sha256(
            self.video.read_bytes()
        ).hexdigest()
        self.subtitle_hash = hashlib.sha256(
            self.subtitle.read_bytes()
        ).hexdigest()

        self.request = {
            "schema_version": 1,
            "workflow": "youtube_production",
            "longform_assets": {
                "video_path": "exports/final/existing.mp4",
                "video_sha256": self.video_hash,
                "subtitle_path": "exports/final/existing.srt",
                "subtitle_sha256": self.subtitle_hash,
            },
        }

        self.context = FakeContext(self.request)
        self.task = SimpleNamespace(
            task_id="longform-test-task",
            assigned_agent="youtube_longform_producer",
            attempts=1,
        )

        self.ffprobe = self.base / "ffprobe.exe"
        self.ffprobe.write_bytes(b"mock executable")

        self.metadata = {
            "format": {"duration": "623.816667"},
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "width": 1920,
                    "height": 1080,
                    "avg_frame_rate": "60/1",
                },
                {
                    "codec_type": "audio",
                    "codec_name": "aac",
                },
            ],
        }

    def tearDown(self):
        self.temp.cleanup()

    def _execute(self, metadata=None):
        probe_result = SimpleNamespace(
            returncode=0,
            stdout=json.dumps(metadata or self.metadata),
            stderr="",
        )

        def fake_music(source, output, *args, **kwargs):
            output.write_bytes(b"locally-mixed-video-fixture")
            Path(str(output) + '.music.json').write_text('{}', encoding='utf-8')
            return {}

        with (
            patch("integrations.youtube_background_music.mix", side_effect=fake_music),
            patch("integrations.youtube_local_render.executable", return_value="ffmpeg"),
            patch.object(Path, "home", return_value=self.home),
            patch.object(
                production, "PROJECT_ROOT", self.maker_root
            ),
            patch(
                "shutil.which", return_value=str(self.ffprobe)
            ),
            patch(
                "subprocess.run", return_value=probe_result
            ) as run,
        ):
            result = longform.execute_longform_production_stage(
                self.task, self.context, WORKFLOW_ID
            )

        return result, run

    def test_registers_verified_existing_video_and_subtitles(self):
        result, run = self._execute()

        self.assertEqual(result["status"], "completed")
        self.assertEqual(
            result["production_method"],
            "verified_existing_artifact_with_music",
        )
        self.assertEqual(result["subtitle_cue_count"], 2)
        self.assertEqual(result["fast_caption_cue_count"], 1)
        self.assertEqual(result["readability_status"], "attention_required")
        self.assertEqual(
            result["visual_caption_qa_status"], "not_assessed"
        )

        self.assertTrue(self.context.checkpoint_called)
        checkpoint = self.context.checkpoint_payload
        self.assertEqual(
            checkpoint["kind"], "youtube_longform_registration"
        )
        self.assertEqual(checkpoint["stage"], "longform_production")
        self.assertNotEqual(checkpoint["video_sha256"], self.video_hash)
        self.assertEqual(
            checkpoint["subtitle_sha256"], self.subtitle_hash
        )
        self.assertFalse(checkpoint["publishing_performed"])
        self.assertEqual(checkpoint["external_actions_performed"], [])

        manifest_path = self.maker_root / Path(result["manifest_path"])
        self.assertTrue(manifest_path.is_file())
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["video"]["sha256"], checkpoint["video_sha256"])
        self.assertEqual(
            manifest["subtitles"]["sha256"], self.subtitle_hash
        )
        self.assertEqual(
            manifest["subtitles"]["visual_caption_qa_status"],
            "not_assessed",
        )
        run.assert_called_once()

        self.assertEqual(
            hashlib.sha256(self.video.read_bytes()).hexdigest(),
            self.video_hash,
        )
        self.assertEqual(
            hashlib.sha256(self.subtitle.read_bytes()).hexdigest(),
            self.subtitle_hash,
        )

    def test_rejects_video_hash_mismatch_before_probe(self):
        self.context.request["longform_assets"]["video_sha256"] = "a" * 64

        with (
            patch.object(Path, "home", return_value=self.home),
            patch.object(production, "PROJECT_ROOT", self.maker_root),
            patch("subprocess.run") as run,
        ):
            with self.assertRaises(production.YouTubeProductionError):
                longform.execute_longform_production_stage(
                    self.task, self.context, WORKFLOW_ID
                )

        run.assert_not_called()
        self.assertFalse(self.context.checkpoint_called)

    def test_rejects_path_traversal(self):
        self.context.request["longform_assets"]["video_path"] = (
            "exports/final/../../outside.mp4"
        )

        with (
            patch.object(Path, "home", return_value=self.home),
            patch.object(production, "PROJECT_ROOT", self.maker_root),
            patch("subprocess.run") as run,
        ):
            with self.assertRaises(production.YouTubeProductionError):
                longform.execute_longform_production_stage(
                    self.task, self.context, WORKFLOW_ID
                )

        run.assert_not_called()
        self.assertFalse(self.context.checkpoint_called)

    def test_rejects_invalid_frame_rate(self):
        metadata = json.loads(json.dumps(self.metadata))
        metadata["streams"][0]["avg_frame_rate"] = "30/1"

        with self.assertRaises(production.YouTubeProductionError):
            self._execute(metadata)

        self.assertFalse(self.context.checkpoint_called)

    def test_rejects_overlapping_subtitle_cues(self):
        content = (
            "1\n00:00:00,000 --> 00:00:02,000\nFirst cue.\n\n"
            "2\n00:00:01,900 --> 00:00:03,000\nSecond cue.\n"
        )

        with self.assertRaises(production.YouTubeProductionError):
            longform._parse_srt(content.encode("utf-8"), 10.0)

    def test_rejects_subtitle_cue_past_video_end(self):
        content = (
            "1\n00:00:09,000 --> 00:00:11,000\nOut of bounds.\n"
        )

        with self.assertRaises(production.YouTubeProductionError):
            longform._parse_srt(content.encode("utf-8"), 10.0)

    def test_rejects_invalid_subtitle_numbering(self):
        content = (
            "2\n00:00:00,000 --> 00:00:01,000\nWrong number.\n"
        )

        with self.assertRaises(production.YouTubeProductionError):
            longform._parse_srt(content.encode("utf-8"), 10.0)


    def test_handler_routes_longform_stage_to_registration_executor(self):
        task = SimpleNamespace(task_id="longform-routing-task")
        context = object()
        expected_result = {
            "status": "completed",
            "stage": "longform_production",
        }

        with (
            patch.object(
                production,
                "validate_workflow_binding",
                return_value="longform_production",
            ) as validate,
            patch(
                "integrations.youtube_longform.execute_longform_production_stage",
                return_value=expected_result,
            ) as execute,
        ):
            handler = production.build_youtube_production_handler(
                WORKFLOW_ID
            )
            result = handler(task, context)

        self.assertEqual(result, expected_result)
        validate.assert_called_once_with(task, context, WORKFLOW_ID)
        execute.assert_called_once_with(task, context, WORKFLOW_ID)



if __name__ == "__main__":
    unittest.main()