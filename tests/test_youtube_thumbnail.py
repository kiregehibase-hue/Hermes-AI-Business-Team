import unittest
from unittest.mock import patch

from integrations import youtube_production as production
from integrations import youtube_thumbnail as thumbnail


class YouTubeThumbnailSafetyTests(unittest.TestCase):
    def test_thumbnail_stage_fails_closed_without_original_artwork(self):
        task = object()
        context = object()

        with patch.object(
            thumbnail, "shutil"
        ) as shutil_mock, patch.object(
            thumbnail, "subprocess"
        ) as subprocess_mock:
            with self.assertRaisesRegex(
                production.YouTubeProductionError,
                "original artwork and originality verification",
            ):
                thumbnail.execute_thumbnail_stage(
                    task, context, "youtube-production-test"
                )

        shutil_mock.which.assert_not_called()
        subprocess_mock.run.assert_not_called()

    def test_rejected_thumbnail_stage_does_not_create_checkpoint(self):
        class FakeContext:
            def __init__(self):
                self.checkpoint_called = False

            def checkpoint(self, payload):
                self.checkpoint_called = True

        context = FakeContext()

        with self.assertRaises(production.YouTubeProductionError):
            thumbnail.execute_thumbnail_stage(
                object(), context, "youtube-production-test"
            )

        self.assertFalse(context.checkpoint_called)

    def test_rejected_thumbnail_stage_does_not_need_task_fields(self):
        with self.assertRaises(production.YouTubeProductionError):
            thumbnail.execute_thumbnail_stage(
                None, None, "youtube-production-test"
            )


if __name__ == "__main__":
    unittest.main()