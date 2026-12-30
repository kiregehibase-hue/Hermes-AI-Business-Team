import json, math, sys, tempfile, unittest, wave
from array import array
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from integrations import hermes_media_resources as usage
from integrations import youtube_background_music as music
from integrations import youtube_local_render as media
from integrations import youtube_autonomy_stages as stages
import hermes_daily_distribution as distribution

class MemoryTests(unittest.TestCase):
    def test_thread_limits_preserve_command(self):
        cmd=usage.bounded_command(['ffmpeg','-i','input','-c:v','libx264','out'])
        self.assertEqual(cmd[1:7],['-filter_threads','1','-filter_complex_threads','1','-threads','2'])
        self.assertEqual(cmd[7:],['-i','input','-c:v','libx264','out'])
        self.assertEqual(usage.bounded_command(['ffprobe','-version']),['ffprobe','-version'])

    def test_wave_streaming_preserves_samples(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'score.wav'
            samples=[math.sin(i/23)*.8 for i in range(70001)]
            music._write_wave(p,samples)
            with wave.open(str(p),'rb') as f:actual=f.readframes(f.getnframes())
            expected=array('h',(max(-32767,min(32767,round(x*32767))) for x in samples))
            if sys.byteorder!='little':expected.byteswap()
            self.assertEqual(actual,expected.tobytes())

    def test_metrics_scope_and_sequential_child(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'metrics.jsonl'
            with usage.metrics_scope(p):
                r=usage.run([sys.executable,'-c','print(42)'],text=True)
            self.assertEqual(r.stdout.strip(),'42')
            row=json.loads(p.read_text().splitlines()[0])
            self.assertEqual(row['exit_code'],0)
            self.assertGreaterEqual(row['seconds'],0)

    def test_streaming_audio_matches_legacy(self):
        try:ffmpeg=media.executable('ffmpeg')
        except ValueError:self.skipTest('FFmpeg unavailable')
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'voice.wav'
            with wave.open(str(p),'wb') as out:
                out.setparams((1,2,music.RATE,0,'NONE','not compressed'))
                data=array('h',(round(8000*math.sin(i*2*math.pi*320/music.RATE)) for i in range(music.RATE*2)))
                if sys.byteorder!='little':data.byteswap()
                out.writeframes(data.tobytes())
            self.assertEqual(music.audio_qa(p,ffmpeg,2),music._legacy_audio_qa(p,ffmpeg,2))

    def test_silence_still_rejected(self):
        try:ffmpeg=media.executable('ffmpeg')
        except ValueError:self.skipTest('FFmpeg unavailable')
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'silence.wav'
            with wave.open(str(p),'wb') as out:
                out.setparams((1,2,music.RATE,0,'NONE','not compressed'))
                out.writeframes(b'\0'*(music.RATE*4))
            with self.assertRaises(ValueError):music.audio_qa(p,ffmpeg,2)

    def test_stage_measurement_records_failure(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'metrics.jsonl'
            with usage.metrics_scope(p),patch.object(stages,'_execute',side_effect=ValueError('fixture')):
                with self.assertRaises(ValueError):stages.execute('research',None,None,'fixture')
            row=json.loads(p.read_text().splitlines()[0])
            self.assertEqual(row['stage'],'research')
            self.assertFalse(row['success'])

    def test_scene_recovery_requires_matching_inputs_and_hash(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);old=root/'video.attempt-001';new=root/'video.attempt-002'
            old.mkdir();new.mkdir()
            image=root/'image.png';voice=root/'voice.wav'
            image.write_bytes(b'image');voice.write_bytes(b'voice')
            signature=media.scene_signature(image,voice,1,.5,5)
            clip=old/'clip-000.mp4';clip.write_bytes(b'complete scene')
            (old/'clip-000.checkpoint.json').write_text(json.dumps(
                {'signature':signature,'sha256':media.digest(clip)}))
            output=new/clip.name
            self.assertTrue(media.restore_scene(new,output,signature))
            self.assertEqual(output.read_bytes(),clip.read_bytes())
            other=root/'video.attempt-003';other.mkdir()
            clip.write_bytes(b'tampered')
            # The second attempt has no completed checkpoint, so cannot be reused.
            self.assertFalse(media.restore_scene(other,other/clip.name,signature))

    def test_severe_pressure_defers_subprocesses(self):
        with patch.object(distribution.loop,'cfg',return_value={'channel_id':'fixture'}), \
             patch.object(distribution.loop,'cache'),patch.object(distribution.loop,'cached',return_value=None), \
             patch.object(distribution,'resources',return_value={'memory_available_bytes':100*1024**2,
                 'pause_reason':'available memory below 1 GiB'}), \
             patch.object(distribution.loop,'collect') as collect, \
             patch.object(distribution.loop,'dashboard'),patch.object(distribution,'report') as report:
            distribution.run_daily(None,None)
            collect.assert_not_called()
            self.assertIn('Analytics refresh deferred under severe memory pressure',report.call_args.args[3])

if __name__=='__main__':unittest.main()
