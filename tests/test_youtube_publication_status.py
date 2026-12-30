import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import youtube_autonomous_team as team


class PublicationStatusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = patch.object(team, 'BASE', Path(self.tmp.name))
        self.base.start()
        self.c = team.db()
        self.c.execute("insert into jobs(wid,ids,angle,dry,state,manifest,video_id,created,updated) values('auto-seismic-test','[]','magnitude',0,'processing','manifest.json','video',?,?)", (team.iso(), team.iso()))
        self.c.commit()

    def tearDown(self):
        self.c.close()
        self.base.stop()
        self.tmp.cleanup()

    def check_status(self, upload, progress, privacy):
        result = {'status': {'uploadStatus': upload, 'privacyStatus': privacy},
                  'processing': {'processingStatus': progress}}
        with patch.object(team, 'google', return_value=result):
            team.refresh_publications(self.c)
        return self.c.execute('select state from jobs').fetchone()[0]

    def test_only_confirmed_public_processed_video_is_published(self):
        self.assertEqual(self.check_status('uploaded', 'processing', 'public'), 'processing')
        self.assertEqual(self.check_status('processed', 'succeeded', 'public'), 'published')
        self.assertEqual(self.check_status('processed', 'succeeded', 'private'), 'uploaded_private')

    def test_rejected_video_is_reported_without_reupload(self):
        self.assertEqual(self.check_status('rejected', 'failed', 'private'), 'publication_failed')
        self.assertEqual(self.c.execute("select count(*) from incidents where kind='publication_failed'").fetchone()[0], 1)

    def test_status_failure_does_not_invent_publication(self):
        with patch.object(team, 'google', side_effect=RuntimeError('unavailable')):
            team.refresh_publications(self.c)
        self.assertEqual(self.c.execute('select state from jobs').fetchone()[0], 'processing')
        self.assertEqual(self.c.execute("select count(*) from incidents where kind='publication_status_unavailable'").fetchone()[0], 1)


if __name__ == '__main__':
    unittest.main()
