import json,sys,tempfile,unittest
from contextlib import closing,ExitStack
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import hermes_daily_distribution as dist
import hermes_platform_adapters as api
import youtube_autonomous_team as loop

class FakeHTTP:
    token='fixture'
    def __init__(self,answers):self.answers=list(answers);self.calls=[]
    def request(self,*args,**kw):
        self.calls.append((args,kw))
        answer=self.answers.pop(0)
        if isinstance(answer,Exception):raise answer
        return answer

def ok(data=None,headers=None):return 200,headers or {},data or {}

class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.video=Path(self.tmp.name)/'video.mp4';self.video.write_bytes(b'fixture')
        self.content={'id':'content','title':'Earth signals','description':'A comparison',
                      'tags':['EarthScience'],'video':str(self.video),'duration':30,
                      'dry_run':False,'qa_passed':True}
    def tearDown(self):self.tmp.cleanup()
    def grant(self,p,account='123'):
        return api.Grant(p,account,True,'2026-12-27',tuple(api.SCOPES.get(p,())))
    def exercise(self,platform,account,answers,expected):
        io=FakeHTTP(answers);saved=[]
        a=api.Adapter(self.grant(platform,account),self.content,io,lambda s:saved.append(dict(s)))
        s={'phase':'identity'}
        for _ in range(12):
            s=a.step(s)
            if s['phase']=='published':break
        self.assertEqual(s['post_id'],expected)
        self.assertTrue(any('inflight' in x for x in saved))
        self.assertEqual(len(io.answers),0)
        return s
    def test_instagram(self):
        self.exercise('instagram','123',[ok({'id':'123'}),ok({'id':'456'}),ok({'success':True}),
          ok({'status_code':'FINISHED'}),ok({'id':'789'}),
          ok({'id':'789','media_product_type':'REELS','permalink':'https://www.instagram.com/reel/789/'})],'789')
    def test_facebook(self):
        self.exercise('facebook','123',[ok({'id':'123'}),ok({'video_id':'456'}),ok({'success':True}),
          ok({'success':True}),ok({'status':{'publishing_phase':{'status':'completed','publish_status':'published'}}})],'456')
    def test_linkedin(self):
        self.exercise('linkedin','urn:li:organization:123',[ok({'id':123}),
          ok({'value':{'video':'urn:li:video:abc','uploadToken':'','uploadInstructions':[
            {'firstByte':0,'lastByte':6,'uploadUrl':'https://www.linkedin.com/upload'}]}}),
          ok(headers={'ETag':'part'}),ok(),ok({'status':'AVAILABLE'}),
          ok(headers={'x-restli-id':'urn:li:share:456'}),ok({'id':'urn:li:share:456','lifecycleState':'PUBLISHED'})],
          'urn:li:share:456')
    def test_authorization_and_cost_gates(self):
        for p in ('instagram','facebook','linkedin'):
            with self.assertRaises(api.Blocked):api.authorize(api.Grant(p,'123'),self.content)
            with self.assertRaises(api.Blocked):api.authorize(self.grant(p),dict(self.content,dry_run=True))
        for p in ('x','tiktok'):
            with self.assertRaises(api.Blocked):api.authorize(self.grant(p),self.content)
    def test_uncertain_mutation_is_checkpointed(self):
        io=FakeHTTP([ok({'id':'123'}),TimeoutError()]);saved=[]
        a=api.Adapter(self.grant('instagram'),self.content,io,lambda s:saved.append(dict(s)))
        state=a.step({'phase':'identity'})
        with self.assertRaises(api.Uncertain):a.step(state)
        self.assertEqual(saved[-1]['inflight'],'create')
        with self.assertRaises(api.Uncertain):a.step(state)
        self.assertEqual(len(io.calls),2)
    def test_rate_limit_and_metadata(self):
        io=FakeHTTP([(429,{'Retry-After':'120'},{})]);saved=[]
        a=api.Adapter(self.grant('instagram'),self.content,io,lambda s:saved.append(dict(s)))
        with self.assertRaises(api.Retry) as e:a.step({'phase':'identity'})
        self.assertEqual(e.exception.seconds,120)
        self.assertLessEqual(len(api.metadata('x','a'*300,'b'*300,[])['text']),280)
    def test_tiktok_protocol_fixture_only(self):
        # No HTTP transport or real grant is used. Production authorization blocks this deployment.
        io=FakeHTTP([ok({'data':{'creator_username':'123','privacy_level_options':['PUBLIC_TO_EVERYONE'],
                                  'max_video_post_duration_sec':60}}),
                     ok({'data':{'publish_id':'fixture','upload_url':'https://open-upload.tiktokapis.com/video/'}}),
                     ok(),ok({'data':{'status':'PUBLISH_COMPLETE','publicaly_available_post_id':['456']}})])
        grant=self.grant('tiktok')
        grant=api.Grant(**dict(grant.__dict__,product_reviewed=True,creator_consent=True,
                               consent_content_id='content',privacy='PUBLIC_TO_EVERYONE'))
        with patch.object(api,'authorize'):
            a=api.Adapter(grant,self.content,io,lambda s:None);s={'phase':'identity'}
            for _ in range(4):s=a.step(s)
        self.assertEqual(s['post_id'],'456')
        with self.assertRaises(api.Blocked):api.authorize(grant,self.content)
    def test_signed_host_rejected_before_network(self):
        with self.assertRaises(api.Blocked):
            api.HTTP('fixture').request('GET','https://example.com/steal')

class SchedulerTests(unittest.TestCase):
    def test_legacy_archive_cache_without_candidates_is_refreshed(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(loop,'BASE',Path(tmp)/'legacy'),\
             closing(loop.db()) as c:
            loop.cache(c,'archive_checked',{'at':loop.iso(),'matches':3})
            with patch.object(loop.sources,'discover',return_value={'matches':[]}),\
                 patch.object(loop.sources,'discover_archive',return_value={'matches':['fixture']}) as archive,\
                 patch.object(loop,'select',side_effect=[[],['a','b','c']]),\
                 patch.object(loop,'choose_angle',return_value='magnitude'):
                row=dist.plan_long(c,dist.local_day(),[])
            self.assertEqual(row['state'],'planned')
            archive.assert_called_once()
            self.assertEqual(loop.cached(c,'archive_candidates'),['fixture'])
    def test_paused_scheduler_creates_work_without_rendering(self):
        with tempfile.TemporaryDirectory() as tmp,ExitStack() as stack:
            base=Path(tmp)
            stack.enter_context(patch.object(loop,'BASE',base/'legacy'))
            stack.enter_context(patch.object(dist,'BASE',base/'dist'))
            stack.enter_context(patch.object(loop,'cfg',return_value={'channel_id':'channel','publish_interval_days':2}))
            stack.enter_context(patch.object(loop,'collect',return_value=None))
            stack.enter_context(patch.object(loop,'dashboard',return_value={}))
            stack.enter_context(patch.object(loop,'google',side_effect=AssertionError('No publishing')))
            stack.enter_context(patch.object(dist,'resources',return_value={'pause_reason':'low memory',
                'memory_available_bytes':512*1024**2,'disk_free_bytes':10*1024**3,'cpu_percent':10}))
            stack.enter_context(patch.object(loop.sources,'discover',return_value={'matches':[]}))
            stack.enter_context(patch.object(loop,'select',return_value=['a','b','c']))
            stack.enter_context(patch.object(loop,'choose_angle',return_value='magnitude'))
            prepare=stack.enter_context(patch.object(dist,'prepare_planned_workflow'))
            process=stack.enter_context(patch.object(loop,'process'))
            with closing(loop.db()) as c,closing(dist.connect()) as d:
                dist.run_daily(c,d)
                self.assertEqual(c.execute('select state from jobs').fetchone()[0],'planned')
                prepare.assert_called_once()
                process.assert_not_called()
    def test_daily_targets_and_recovery(self):
        self.assertEqual(dist.plan_counts(0,0),{'longform':3,'shorts':5})
        self.assertEqual(dist.plan_counts(2,4,1,1),{'longform':0,'shorts':0})
        with tempfile.TemporaryDirectory() as tmp,ExitStack() as stack:
            base=Path(tmp)
            stack.enter_context(patch.object(loop,'BASE',base/'legacy'))
            stack.enter_context(patch.object(dist,'BASE',base/'dist'))
            stack.enter_context(patch.object(loop,'cfg',return_value={'channel_id':'channel','publish_interval_days':2}))
            stack.enter_context(patch.object(loop,'collect',return_value=None))
            stack.enter_context(patch.object(loop,'dashboard',return_value={}))
            stack.enter_context(patch.object(loop,'google',side_effect=AssertionError('No network')))
            stack.enter_context(patch.object(dist,'resources',return_value={'pause_reason':None}))
            stack.enter_context(patch.object(loop.sources,'discover',return_value={'matches':[]}))
            stack.enter_context(patch.object(loop,'select',return_value=['a','b','c']))
            stack.enter_context(patch.object(loop,'choose_angle',return_value='magnitude'))
            def interrupted(c,row,config):loop.setjob(c,row['wid'],state='retry')
            stack.enter_context(patch.object(loop,'process',side_effect=interrupted))
            with closing(loop.db()) as c,closing(dist.connect()) as d:
                dist.run_daily(c,d);dist.run_daily(c,d)
                self.assertEqual(c.execute('select count(*) from jobs').fetchone()[0],1)
                self.assertEqual(c.execute('select state from jobs').fetchone()[0],'retry')
                self.assertEqual(d.execute('select count(*) from publications').fetchone()[0],0)
                report=dist.report(c,d)
                self.assertEqual(report['completed_today'],{'longform':0,'shorts':0})
                self.assertEqual(report['published_by_platform']['youtube'],0)
    def test_youtube_short_upload_and_verified_timestamp(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(dist,'BASE',Path(tmp)/'dist'),\
             patch.object(loop,'BASE',Path(tmp)/'legacy'),closing(loop.db()) as alerts,closing(dist.connect()) as c:
            now=loop.iso()
            c.execute("insert into content(id,format,sha,manifest,state,created,updated) values('short','shorts','hash','fixture','completed',?,?)",(now,now))
            c.commit();dist.add_publication(c,'short','youtube','channel','hash','pending')
            analytics={'channel_id':'channel','daily':{'status':'available'},'uploads_playlist':'playlist'}
            def google(op,**kw):
                if op=='publish':return {'video_id':'abcdefghijk','privacy':'public'}
                if op=='video_status':return {'status':{'privacyStatus':'public','uploadStatus':'processed'}}
                if op=='recent':return {'videos':[{'id':'abcdefghijk','status':{'privacyStatus':'public'},
                    'snippet':{'channelId':'channel','description':'Hermes reference short','publishedAt':'2026-12-27T14:00:00Z'}}]}
                raise AssertionError(op)
            with patch.object(loop,'google',side_effect=google) as calls,patch.object(loop,'finish_thumbnail'):
                dist.publish_shorts(c,'channel',analytics,2,alerts,True)
                dist.publish_shorts(c,'channel',analytics,2,alerts)
                dist.sync_publication_times(c,analytics)
                dist.publish_shorts(c,'channel',analytics,2,alerts,True)
            row=c.execute('select * from publications').fetchone()
            self.assertEqual(row['state'],'published')
            self.assertEqual(row['published'],'2026-12-27T14:00:00Z')
            self.assertEqual(sum(x.args[0]=='publish' for x in calls.call_args_list),1)
    def test_uncertain_upload_is_not_replaced_by_new_video(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(dist,'BASE',Path(tmp)/'dist'),\
             patch.object(loop,'BASE',Path(tmp)/'legacy'),closing(loop.db()) as alerts,closing(dist.connect()) as c:
            now=loop.iso()
            for cid in ('one','two'):
                c.execute("insert into content(id,format,sha,manifest,state,created,updated) values(?,'shorts',?,?,'completed',?,?)",
                          (cid,cid,cid,now,now))
                c.commit();dist.add_publication(c,cid,'youtube','channel',cid,'pending')
            with patch.object(loop,'google',side_effect=TimeoutError()) as calls:
                a={'channel_id':'channel','daily':{'status':'available'}}
                dist.publish_shorts(c,'channel',a,2,alerts,True)
                allowed,_=dist.publication_window(alerts,c,'channel',2)
                self.assertFalse(allowed)
            self.assertEqual(calls.call_count,1)
            self.assertEqual(c.execute("select count(*) from publications where state='uncertain'").fetchone()[0],1)
    def test_legacy_state_and_shared_cadence(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(dist,'BASE',Path(tmp)/'dist'),\
             patch.object(loop,'BASE',Path(tmp)/'legacy'),closing(loop.db()) as legacy,closing(dist.connect()) as c:
            now=loop.iso()
            legacy.execute("""insert into jobs(wid,ids,angle,dry,state,video_id,created,updated)
                values('long','[]','magnitude',0,'published','abcdefghijk',?,?)""",(now,now))
            legacy.commit()
            c.execute("""insert into content(id,format,sha,state,created,updated)
                values('long','longform','hash','completed',?,?)""",(now,now));c.commit()
            dist.add_publication(c,'long','youtube','channel','hash','pending')
            dist.sync_legacy_states(legacy,c,'channel')
            p=c.execute('select * from publications').fetchone()
            self.assertEqual((p['state'],p['progress'],p['post_id']),('published',100,'abcdefghijk'))
            allowed,fmt=dist.publication_window(legacy,c,'channel',2)
            self.assertFalse(allowed);self.assertEqual(fmt,'longform')
            legacy.execute("update jobs set state='held' where wid='long'");legacy.commit()
            dist.sync_legacy_states(legacy,c,'channel')
            self.assertEqual(c.execute('select state from publications').fetchone()[0],'rejected')
    def test_checkpointed_short_bundle_recovered(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(dist,'BASE',Path(tmp)/'dist'),\
             patch.object(loop,'BASE',Path(tmp)/'legacy'),closing(dist.connect()) as c:
            now=loop.iso();cid='auto-seismic-123456789012345678901234'
            c.execute("insert into content(id,format,state,created,updated,attempts) values(?,'shorts','retry',?,?,1)",(cid,now,now));c.commit()
            p=loop.BASE/'distribution-shorts'/cid/'attempt-001';p.mkdir(parents=True)
            video=p/'finished.mp4';video.write_bytes(b'fixture video')
            score=p/'finished.score.wav';score.write_bytes(b'fixture score')
            stem=p/'finished.ducked.wav';stem.write_bytes(b'fixture stem')
            sha=dist.music.sha256
            record={'version':dist.music.VERSION,'output_sha256':sha(video),
                'license':{'license':'fixture','sha256':sha(score)},'track':score.name,
                'ducked_stem':stem.name,'ducked_stem_sha256':sha(stem),
                'audio_qa':{'accepted':True,'full_decode':True}}
            (p/'finished.mp4.music.json').write_text(json.dumps(record))
            (p/'publication.json').write_text(json.dumps({'workflow_id':cid,'channel_id':'channel',
                'title':'Fixture','description':'Local fixture',
                'dry_run':False,'qa':{'accepted':True},'video':{'name':video.name,'sha256':sha(video)}}))
            row=c.execute('select * from content').fetchone()
            self.assertTrue(dist.recover_short(c,row,'channel'))
            self.assertEqual(c.execute('select state from content').fetchone()[0],'completed')
            self.assertEqual(c.execute('select count(*) from publications').fetchone()[0],1)

if __name__=='__main__':unittest.main()
