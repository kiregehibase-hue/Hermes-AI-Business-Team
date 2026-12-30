import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from integrations import youtube_background_music as music
from integrations import youtube_local_render as media


class BackgroundMusicTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_original_score_is_deterministic_and_format_specific(self):
        a = music.compose(self.root/'a.wav', 4, 'one', 'quiet nature', 'longform')
        b = music.compose(self.root/'b.wav', 4, 'one', 'quiet nature', 'longform')
        c = music.compose(self.root/'c.wav', 4, 'one', 'quiet nature', 'shorts')
        self.assertEqual(a['sha256'], b['sha256'])
        self.assertNotEqual(a['sha256'], c['sha256'])
        self.assertEqual(a['mood'], 'reflective')
        self.assertIn('no third-party', a['license'])

    def test_mix_provenance_and_no_double_mix(self):
        try:
            ffmpeg = media.executable('ffmpeg')
        except ValueError:
            self.skipTest('FFmpeg unavailable')
        src=self.root/'voice.mp4'; out=self.root/'mixed.mp4'
        subprocess.run([ffmpeg,'-v','error','-nostdin','-n','-f','lavfi','-i',
            'color=size=160x90:rate=24:duration=5','-f','lavfi','-i',
            'sine=frequency=320:sample_rate=24000:duration=5',
            '-c:v','libx264','-c:a','aac','-shortest',str(src)],check=True,capture_output=True)
        result=music.mix(src,out,5,'fixture','science','shorts',ffmpeg)
        self.assertTrue(result['audio_qa']['full_decode'])
        self.assertGreater(result['audio_qa']['music_correlation'],0)
        self.assertEqual(music.verified_record(out)['output_sha256'],music.sha256(out))
        with self.assertRaises(ValueError):
            music.mix(src,out,5,'fixture','science','shorts',ffmpeg)
        with self.assertRaises(ValueError):
            music.mix(out,self.root/'twice.mp4',5,'fixture','science','shorts',ffmpeg)
        (self.root/result['track']).write_bytes(b'tampered')
        with self.assertRaises(ValueError):
            music.verified_record(out)


if __name__ == '__main__':
    unittest.main()
