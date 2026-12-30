"""Exercise the real derived-Shorts renderer using local acceptance assets only."""
from pathlib import Path
from datetime import datetime,timezone
from contextlib import closing
from unittest.mock import patch
import json,os,shutil
import hermes_daily_distribution as dist
import youtube_autonomous_team as loop
from integrations import youtube_background_music as music

def main():
    run=loop.ROOT/'state'/'hermes-distribution-acceptance'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    source=loop.ROOT/'state/youtube-music-acceptance/20261227T140746184722Z/longform'
    bundle=run/'youtube-autonomy'/'fixture';bundle.mkdir(parents=True)
    for name in ('finished.mp4','finished.mp4.music.json','finished.score.wav','finished.ducked.wav',
                 'narration.mp4','clip-001.mp4'):
        try:os.link(source/name,bundle/name)
        except OSError:shutil.copy2(source/name,bundle/name)
    script=json.loads((loop.ROOT/'state/youtube-autonomy/jobs/auto-seismic-465aa49ad49f9e8f201629b6/script_revision.attempt-001.json').read_text(encoding='utf-8'))['paragraphs']
    manifest={'workflow_id':'fixture-parent','channel_id':'fixture-channel','dry_run':False,
      'title':'Earth Signals catalog comparison','description':'Local acceptance fixture',
      'narration':script,'qa':{'accepted':True,'music_verified':True},
      'verification':{'passed':True,'event_ids':['fixture']},
      'video':{'name':'finished.mp4','sha256':music.sha256(bundle/'finished.mp4')}}
    (bundle/'fixture.json').write_text(json.dumps(manifest),encoding='utf-8')
    with patch.object(dist,'BASE',run/'distribution'),patch.object(loop,'BASE',run/'youtube-autonomy'):
        with closing(dist.connect()) as c:
            now=loop.iso()
            c.execute("""insert into content(id,format,sha,manifest,state,created,updated,completed_at)
                values('fixture-parent','longform',?,?,'completed',?,?,?)""",
                (manifest['video']['sha256'],str(bundle/'fixture.json'),now,now,now))
            c.execute("""insert into content(id,parent,format,state,created,updated,scene)
                values('auto-seismic-123456789012345678901234','fixture-parent','shorts','queued',?,?,1)""",(now,now))
            c.commit()
            row=c.execute("select * from content where format='shorts'").fetchone()
            print('Rendering isolated dry Short',flush=True)
            path=dist.render_short(c,row,'fixture-channel',dry=True)
            result=json.loads(path.read_text(encoding='utf-8'))
            assert result['dry_run'] is True
            record=music.verified_record(path.parent/result['video']['name'])
            assert c.execute('select count(*) from publications').fetchone()[0]==0
            report={'video':str(path.parent/result['video']['name']),'audio_qa':record['audio_qa'],
                    'license':record['license'],'dry_run':True,'published':False}
            (run/'acceptance.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
            print(json.dumps(report),flush=True)
if __name__=='__main__':main()
