import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from integrations import youtube_production as production


WORKFLOW_ID = "youtube-production-test"


class FakeContext:
    def __init__(self):
        self.workflow_stage_checkpoints = {}
        self.checkpoint_called = False
        self.checkpoint_payload = None

    def workflow_stage_checkpoint(self, stage_name):
        return self.workflow_stage_checkpoints.get(stage_name)

    def checkpoint(self, payload):
        self.checkpoint_called = True
        self.checkpoint_payload = payload


class YouTubeShortsProductionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.home = self.base / "home"
        self.maker_root = self.base / "maker"
        self.project = (
            self.home / "HermesResearch" / "youtube-viral-bot"
        )
        self.footage = self.project / "raw_footage"
        self.footage.mkdir(parents=True)
        self.maker_root.mkdir(parents=True)

        self.source = self.footage / "sample.mp4"
        self.source.write_bytes(b"temporary-fake-source-video")
        self.source_hash = hashlib.sha256(
            self.source.read_bytes()
        ).hexdigest()

        self.bin_dir = self.base / "bin"
        self.bin_dir.mkdir()
        self.ffmpeg = self.bin_dir / "ffmpeg.exe"
        self.ffprobe = self.bin_dir / "ffprobe.exe"
        self.ffmpeg.write_bytes(b"mock executable")
        self.ffprobe.write_bytes(b"mock executable")

        self.context = FakeContext()
        self.task = SimpleNamespace(
            task_id="shorts-production-test-task",
            assigned_agent="youtube_shorts_producer",
            attempts=1,
        )

        validation = {
            "schema_version": 1,
            "kind": "youtube_source_video_validation",
            "workflow": "youtube_production",
            "workflow_id": WORKFLOW_ID,
            "task_id": "source-validation-task",
            "stage": "source_video_validation",
            "status": "completed",
            "source_video_path": "raw_footage/sample.mp4",
            "source_video_size_bytes": self.source.stat().st_size,
            "source_video_sha256": self.source_hash,
            "duration_seconds": 120.0,
            "external_actions_performed": [],
            "publishing_performed": False,
        }

        self.context.workflow_stage_checkpoints[
            "source_video_validation"
        ] = {
            "task_id": "source-validation-task",
            "checkpoint_number": 1,
            "payload": validation,
        }

        self.report_path = self.maker_root / "input-highlights.json"
        self.report = {
            "schema_version": 1,
            "kind": "youtube_highlight_analysis",
            "workflow": "youtube_production",
            "workflow_id": WORKFLOW_ID,
            "task_id": "highlight-analysis-task",
            "source_validation_task_id": "source-validation-task",
            "source_video_path": "raw_footage/sample.mp4",
            "source_video_sha256": self.source_hash,
            "duration_seconds": 120.0,
            "measurement_method": (
                "ffmpeg_astats_per_frame_overall_rms"
            ),
            "candidate_highlights": [
                {
                    "start_seconds": 5.0,
                    "end_seconds": 10.0,
                    "average_rms_db": -5.0,
                    "peak_rms_db": -2.0,
                    "measurement_count": 10,
                },
                {
                    "start_seconds": 10.0,
                    "end_seconds": 15.0,
                    "average_rms_db": -10.0,
                    "peak_rms_db": -7.0,
                    "measurement_count": 10,
                },
                {
                    "start_seconds": 70.0,
                    "end_seconds": 75.0,
                    "average_rms_db": -15.0,
                    "peak_rms_db": -12.0,
                    "measurement_count": 10,
                },
            ],
            "evidence_status": (
                "measured_audio_metrics_not_engagement_verified"
            ),
            "external_actions_performed": [],
            "publishing_performed": False,
        }

        self._write_report_and_checkpoint()

    def tearDown(self):
        self.temp.cleanup()

    def _write_report_and_checkpoint(self):
        content = json.dumps(
            self.report,
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
        self.report_path.write_bytes(content)

        self.context.workflow_stage_checkpoints[
            "highlight_analysis"
        ] = {
            "task_id": "highlight-analysis-task",
            "checkpoint_number": 1,
            "payload": {
                "schema_version": 1,
                "kind": "youtube_highlight_analysis",
                "workflow": "youtube_production",
                "workflow_id": WORKFLOW_ID,
                "task_id": "highlight-analysis-task",
                "stage": "highlight_analysis",
                "status": "completed",
                "source_validation_task_id": "source-validation-task",
                "source_video_path": "raw_footage/sample.mp4",
                "source_video_sha256": self.source_hash,
                "artifact": {
                    "path": "input-highlights.json",
                    "size_bytes": len(content),
                    "sha256": hashlib.sha256(content).hexdigest(),
                },
                "evidence_status": (
                    "measured_audio_metrics_not_engagement_verified"
                ),
                "external_actions_performed": [],
                "publishing_performed": False,
            },
        }

    def _run_renderer(self, probe_width=1080, probe_height=1920):
        durations = {}

        def fake_run(command, **kwargs):
            executable = Path(command[0]).name.lower()

            if executable == "ffmpeg.exe":
                output = Path(command[-1])
                duration = float(command[command.index("-t") + 1])
                output.write_bytes(b"temporary-fake-rendered-short")
                durations[str(output)] = duration
                return SimpleNamespace(
                    returncode=0, stdout="", stderr=""
                )

            if executable == "ffprobe.exe":
                output = str(command[-1])
                metadata = {
                    "format": {
                        "duration": str(durations[output]),
                    },
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": probe_width,
                            "height": probe_height,
                            "avg_frame_rate": "30/1",
                        },
                        {
                            "codec_type": "audio",
                            "codec_name": "aac",
                        },
                    ],
                }
                return SimpleNamespace(
                    returncode=0,
                    stdout=json.dumps(metadata),
                    stderr="",
                )

            raise AssertionError(
                f"Unexpected media executable: {command[0]}"
            )

        def find_executable(name):
            return str(self.bin_dir / f"{name}.exe")

        def fake_music(source, output, seconds, *args, **kwargs):
            output.write_bytes(source.read_bytes())
            Path(str(output) + '.music.json').write_text('{}', encoding='utf-8')
            durations[str(output)] = durations[str(source)]

        with (
            patch("integrations.youtube_background_music.mix", side_effect=fake_music),
            patch.object(Path, "home", return_value=self.home),
            patch.object(
                production, "PROJECT_ROOT", self.maker_root
            ),
            patch(
                "shutil.which", side_effect=find_executable
            ),
            patch(
                "subprocess.run", side_effect=fake_run
            ) as run,
        ):
            result = production._execute_shorts_production_stage(
                self.task,
                self.context,
                WORKFLOW_ID,
            )

        return result, run

    def test_renders_verified_non_overlapping_portrait_shorts(self):
        result, run = self._run_renderer()

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["short_count"], 2)
        self.assertTrue(self.context.checkpoint_called)

        checkpoint = self.context.checkpoint_payload
        self.assertEqual(
            checkpoint["kind"], "youtube_shorts_production"
        )
        self.assertEqual(checkpoint["stage"], "shorts_production")
        self.assertFalse(checkpoint["publishing_performed"])
        self.assertEqual(checkpoint["external_actions_performed"], [])

        shorts = result["shorts"]
        self.assertEqual(len(shorts), 2)
        self.assertTrue(
            all(item["width"] == 1080 for item in shorts)
        )
        self.assertTrue(
            all(item["height"] == 1920 for item in shorts)
        )
        self.assertTrue(
            all(item["video_codec"] == "h264" for item in shorts)
        )
        self.assertTrue(
            all(item["audio_codec"] == "aac" for item in shorts)
        )

        first, second = shorts
        self.assertLessEqual(
            first["end_seconds"], second["start_seconds"]
        )

        ffmpeg_calls = [
            call.args[0]
            for call in run.call_args_list
            if Path(call.args[0][0]).name.lower() == "ffmpeg.exe"
        ]
        self.assertEqual(len(ffmpeg_calls), 2)

        for command in ffmpeg_calls:
            filters = command[command.index("-filter_complex") + 1]
            self.assertIn("boxblur=20:10", filters)
            self.assertIn("1080:1920", filters)
            self.assertIn("-n", command)
            self.assertNotIn("-y", command)

        manifest = (
            self.maker_root / Path(result["manifest_path"])
        )
        self.assertTrue(manifest.is_file())
        self.assertEqual(
            hashlib.sha256(manifest.read_bytes()).hexdigest(),
            result["manifest_sha256"],
        )

    def test_rejects_tampered_highlight_report(self):
        self.report_path.write_bytes(b"tampered report")

        with (
            patch.object(Path, "home", return_value=self.home),
            patch.object(
                production, "PROJECT_ROOT", self.maker_root
            ),
            patch("subprocess.run") as run,
        ):
            with self.assertRaises(production.YouTubeProductionError):
                production._execute_shorts_production_stage(
                    self.task, self.context, WORKFLOW_ID
                )

        run.assert_not_called()
        self.assertFalse(self.context.checkpoint_called)

    def test_rejects_changed_source_video(self):
        self.source.write_bytes(b"changed source video")

        with (
            patch.object(Path, "home", return_value=self.home),
            patch.object(
                production, "PROJECT_ROOT", self.maker_root
            ),
            patch("subprocess.run") as run,
        ):
            with self.assertRaises(production.YouTubeProductionError):
                production._execute_shorts_production_stage(
                    self.task, self.context, WORKFLOW_ID
                )

        run.assert_not_called()
        self.assertFalse(self.context.checkpoint_called)

    def test_rejects_missing_highlight_checkpoint(self):
        del self.context.workflow_stage_checkpoints[
            "highlight_analysis"
        ]

        with (
            patch.object(Path, "home", return_value=self.home),
            patch.object(
                production, "PROJECT_ROOT", self.maker_root
            ),
            patch("subprocess.run") as run,
        ):
            with self.assertRaises(production.YouTubeProductionError):
                production._execute_shorts_production_stage(
                    self.task, self.context, WORKFLOW_ID
                )

        run.assert_not_called()
        self.assertFalse(self.context.checkpoint_called)

    def test_rejects_invalid_portrait_dimensions(self):
        with self.assertRaises(production.YouTubeProductionError):
            self._run_renderer(probe_width=720, probe_height=1280)

        self.assertFalse(self.context.checkpoint_called)



    def test_real_ffmpeg_executor_renders_synthetic_source(self):
        import os
        import subprocess

        local_app_data = os.environ.get("LOCALAPPDATA")
        if not local_app_data:
            self.skipTest("LOCALAPPDATA is unavailable.")

        packages = (
            Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
        )
        ffmpeg_matches = sorted(
            packages.glob("Gyan.FFmpeg*/ffmpeg-*/bin/ffmpeg.exe")
        )
        ffprobe_matches = sorted(
            packages.glob("Gyan.FFmpeg*/ffmpeg-*/bin/ffprobe.exe")
        )
        if not ffmpeg_matches or not ffprobe_matches:
            self.skipTest("Installed FFmpeg/FFprobe was not found.")

        ffmpeg = next(
            (item for item in ffmpeg_matches
             if item.is_file() and not item.is_symlink()),
            None,
        )
        ffprobe = next(
            (item for item in ffprobe_matches
             if item.is_file() and not item.is_symlink()),
            None,
        )
        if ffmpeg is None or ffprobe is None:
            self.skipTest("Usable FFmpeg/FFprobe executable was not found.")

        if self.source.exists():
            self.source.unlink()

        generate_command = [
            str(ffmpeg),
            "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
            "-f", "lavfi",
            "-i", "testsrc2=size=320x180:rate=30:duration=18",
            "-f", "lavfi",
            "-i", "sine=frequency=440:sample_rate=48000:duration=18",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-shortest",
            str(self.source),
        ]
        generated = subprocess.run(
            generate_command,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        self.assertEqual(
            generated.returncode,
            0,
            msg=generated.stderr,
        )
        self.assertTrue(self.source.is_file())
        self.assertGreater(self.source.stat().st_size, 0)

        self.source_hash = hashlib.sha256(
            self.source.read_bytes()
        ).hexdigest()

        validation = self.context.workflow_stage_checkpoints[
            "source_video_validation"
        ]["payload"]
        validation["source_video_size_bytes"] = self.source.stat().st_size
        validation["source_video_sha256"] = self.source_hash
        validation["duration_seconds"] = 18.0

        self.report["source_video_sha256"] = self.source_hash
        self.report["duration_seconds"] = 18.0
        self.report["candidate_highlights"] = [
            {
                "start_seconds": 6.0,
                "end_seconds": 10.0,
                "average_rms_db": -5.0,
                "peak_rms_db": -2.0,
                "measurement_count": 10,
            }
        ]
        self._write_report_and_checkpoint()

        source_hash_before = hashlib.sha256(
            self.source.read_bytes()
        ).hexdigest()

        with (
            patch.object(Path, "home", return_value=self.home),
            patch.object(
                production, "PROJECT_ROOT", self.maker_root
            ),
            patch("shutil.which", return_value=None),
        ):
            result = production._execute_shorts_production_stage(
                self.task,
                self.context,
                WORKFLOW_ID,
            )

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["short_count"], 1)
        self.assertTrue(self.context.checkpoint_called)

        short = result["shorts"][0]
        output = self.maker_root / Path(short["path"])
        self.assertTrue(output.is_file())
        self.assertGreater(output.stat().st_size, 0)
        self.assertEqual(
            hashlib.sha256(output.read_bytes()).hexdigest(),
            short["sha256"],
        )
        self.assertEqual(short["width"], 1080)
        self.assertEqual(short["height"], 1920)
        self.assertEqual(short["video_codec"], "h264")
        self.assertEqual(short["audio_codec"], "aac")
        self.assertEqual(short["fps"], 30.0)
        self.assertGreaterEqual(short["duration_seconds"], 15.0)

        source_hash_after = hashlib.sha256(
            self.source.read_bytes()
        ).hexdigest()
        self.assertEqual(source_hash_before, source_hash_after)

        manifest = self.maker_root / Path(result["manifest_path"])
        self.assertTrue(manifest.is_file())
        self.assertFalse(
            self.context.checkpoint_payload["publishing_performed"]
        )
        self.assertEqual(
            self.context.checkpoint_payload["external_actions_performed"],
            [],
        )



if __name__ == "__main__":
    unittest.main()