"""生活升级：隔离作品目录和数据库，验证权限、完整时间轴和原文件保留。"""
import array,hashlib,io,json,unittest,wave
from datetime import timedelta
from unittest.mock import Mock,patch
import test_companion
from app import life,own_space as space,video_understanding as video
from app.config import Config

def wav():
    buf=io.BytesIO()
    with wave.open(buf,'wb') as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(array.array('h',[800,-800]*8000).tobytes())
    return buf.getvalue()
class LifeVideo(unittest.TestCase):
    def setUp(self):
        test_companion.Companion.setUp(self)
        self.root=patch.object(space,'ROOT',self.path/'own');self.root.start()
        self.cfg.update({'computer':{'enabled':True},'life':{'enabled':True,'autonomous_camera':True,'creative_activities':True,'daily_diary':True},'video':{'enabled':True}},persist=False)
        video._CANCEL.clear()
    def tearDown(self):
        video._CANCEL.clear();self.root.stop();test_companion.Companion.tearDown(self)
    def test_new_works_never_overwrite_user_file(self):
        original=self.path/'我的文件.md';original.write_text('珍贵的原文',encoding='utf-8')
        a=space.create('diary','今天','日记1');b=space.create('diary','今天','日记2')
        self.assertNotEqual(a['filename'],b['filename']);self.assertEqual(original.read_text(encoding='utf-8'),'珍贵的原文')
    def test_artifact_rejects_escape_and_link(self):
        for path in ('../config.json','config.json','/Windows/system.ini'):
            with self.assertRaises(ValueError):space.read('diary',path)
        with self.assertRaises(ValueError):space.folder('../')
    def test_event_archive_append_only(self):
        space.event(self.store,'relax','画画');first=list(space.folder('activities').glob('*.json'))[0];data=first.read_bytes()
        space.event(self.store,'relax','做迷宫');self.assertEqual(first.read_bytes(),data);self.assertEqual(len(space.events()),2)
    def test_life_settings_separate_original_config_unchanged(self):
        self.cfg.path.write_text('{"persona":{"name":"可乐"}}',encoding='utf-8');before=self.cfg.path.read_bytes()
        self.cfg.update({'life':{'enabled':True},'video':{'enabled':True}})
        self.assertEqual(self.cfg.path.read_bytes(),before)
        reread=Config(self.cfg.path);self.assertTrue(reread.get('video','enabled'));self.assertTrue(reread.get('life','enabled'))
    def test_diary_grounded_and_history_preserved(self):
        self.store.add_message('user','我今天出去买东西了')
        space.event(self.store,'relax','完成了一张迷宫')
        self.llm.complete.return_value='今天我做了迷宫，也聊到了买东西。'
        before=self.store.conn().execute('SELECT COUNT(*) FROM messages').fetchone()[0]
        artifact=life.write_diary(self.cfg,self.store,self.llm)
        prompt=self.llm.complete.call_args.args[0]
        self.assertIn('完成了一张迷宫',prompt[-1]['content']);self.assertIn('我今天出去买东西了',prompt[-1]['content'])
        self.assertTrue((space.folder('diary')/artifact['filename']).exists())
        self.assertEqual(before,self.store.conn().execute('SELECT COUNT(*) FROM messages').fetchone()[0])
        first=(space.folder('diary')/artifact['filename']).read_bytes();life.write_diary(self.cfg,self.store,self.llm)
        self.assertEqual(first,(space.folder('diary')/artifact['filename']).read_bytes())
    def test_empty_diary_does_not_invent_day(self):
        self.assertIsNone(life.write_diary(self.cfg,self.store,self.llm,'2020-01-01'));self.llm.complete.assert_not_called()
    def test_camera_permissions_quota_and_gap(self):
        self.cfg.update({'life':{'autonomous_camera':False}},persist=False)
        with patch.object(life.subprocess,'run') as capture:
            with self.assertRaises(ValueError):life.camera_peek(self.cfg,self.store)
            capture.assert_not_called()
        self.cfg.update({'life':{'autonomous_camera':True}},persist=False)
        self.assertTrue(life.camera_due(self.cfg,self.store))
        self.store.set_state('kele_camera_attempt_at',space.now().isoformat());self.assertFalse(life.camera_due(self.cfg,self.store))
        self.store.set_state('kele_camera_attempt_at',(space.now()-timedelta(hours=3)).isoformat())
        self.store.set_state('kele_camera_count_'+str(space.now().date()),4);self.assertFalse(life.camera_due(self.cfg,self.store))
    def test_camera_busy_does_not_capture(self):
        with patch('app.audio_coord.AudioLease') as lease,patch.object(life.subprocess,'run') as capture:
            lease.return_value.acquire.return_value=False
            life.camera_peek(self.cfg,self.store);capture.assert_not_called()
            lease.return_value.close.assert_called_once()
    def test_camera_single_frame_no_photo_files(self):
        with patch('app.audio_coord.AudioLease') as lease,patch.object(life.subprocess,'run',return_value=Mock(returncode=0,stdout=b'\xff\xd8image')),patch.object(life.vision,'stream_reply',return_value=iter(['电脑前有一把椅子。'])):
            lease.return_value.acquire.return_value=True
            row=life.camera_peek(self.cfg,self.store)
            self.assertEqual(row['kind'],'camera_observation');lease.return_value.close.assert_called_once()
        self.assertFalse(list(space.ROOT.rglob('*.jpg')))
    def test_camera_failure_still_releases(self):
        with patch('app.audio_coord.AudioLease') as lease,patch.object(life.subprocess,'run',return_value=Mock(returncode=1,stdout=b'')):
            lease.return_value.acquire.return_value=True
            row=life.camera_peek(self.cfg,self.store);self.assertEqual(row['kind'],'camera_failed');lease.return_value.close.assert_called_once()
    def test_relax_maze_and_music_real_artifacts(self):
        for kind in ('maze','music'):
            result=life.relax(self.cfg,self.store,self.llm,kind)
            a=result['artifact'];data,_=space.read(a['kind'],a['filename']);self.assertGreater(len(data),100)
            if kind=='music':
                with wave.open(io.BytesIO(data)) as w:self.assertEqual(w.getnframes()/w.getframerate(),12)
            else:self.assertIn('解法'.encode(),data)
    def test_relax_story_marked_fiction(self):
        self.llm.complete.return_value='森林里的小汽水。'
        result=life.relax(self.cfg,self.store,self.llm,'story');a=result['artifact']
        self.assertIn('虚构创作'.encode(),space.read(a['kind'],a['filename'])[0])
    def test_video_urls_do_not_allow_private_or_other_pages(self):
        self.assertTrue(video.public_source('https://www.bilibili.com/video/BV1abc'))
        for u in ('https://www.bilibili.com/account','https://www.youtube.com/','file:///C:/a.mp4','http://localhost/a.mp4','https://www.bilibili.com:999/video/BV1'):
            self.assertFalse(video.public_source(u))
    def test_video_negation_status_stop(self):
        self.assertEqual(video.intent('把这段视频看完'),'start');self.assertEqual(video.intent('视频分析好了吗'),'status');self.assertEqual(video.intent('停止视频理解'),'stop')
        self.assertIsNone(video.intent('不要分析这个视频'));self.assertIsNone(video.intent('看看我'))
    def test_video_permissions_reject_before_browser(self):
        self.cfg.update({'video':{'enabled':False}},persist=False)
        with patch.object(video.browser,'read') as read:
            with self.assertRaises(ValueError):video.start(self.cfg,self.store)
            read.assert_not_called()
    def test_video_restart_records_interruption(self):
        self.store.set_state('kele_video_job',{'state':'analyzing','progress':49})
        video.recover(self.store)
        self.assertEqual(self.store.get_state('kele_video_job')['state'],'interrupted')
    def test_async_video_task_completes_and_unlocks(self):
        source=self.path/'原片.mp4';source.write_bytes(b'video')
        outcome={'state':'completed','progress':100,'title':'视频','summary':'实际分析完成'}
        with patch.object(video,'analyze',return_value=outcome):
            video.start(self.cfg,self.store,str(source))
            video._THREAD.join(10)
        self.assertFalse(video._THREAD.is_alive());self.assertFalse(video._LOCK.locked())
        self.assertEqual(self.store.get_state('kele_video_job')['state'],'completed')
    def test_voice_video_source_explicit(self):
        self.assertEqual(video.requested_source('分析整个视频 https://www.bilibili.com/video/BVtest。'),'https://www.bilibili.com/video/BVtest')
        self.assertEqual(video.requested_source(r'分析这个视频 C:\我的视频\假日.mp4'),r'C:\我的视频\假日.mp4')
    def analyze_mock(self,duration=46,audio_fail=False,visual_fail=False):
        path=self.path/'原始视频.mp4';path.write_bytes(b'unchanged video');original=path.read_bytes()
        recorder=Mock();recorder.transcribe.return_value={'ok':not audio_fail,'text':'这是第一段对白。'}
        llm=Mock();llm.complete.return_value='按时间轴整理的内容与不确定之处。'
        def decode(args,timeout=90):return wav() if 'wav' in args else b'\xff\xd8image'
        with patch.object(video,'probe',return_value=(duration,True,True)),patch.object(video,'tools',return_value=('ffmpeg','ffprobe')),patch.object(video,'run',side_effect=decode),patch('app.voice.VoiceEngine',return_value=recorder),patch('app.llm.LLM',return_value=llm),patch.object(video,'describe_frames',side_effect=ValueError('失败') if visual_fail else None,return_value='画面中有角色移动。'):
            result=video.analyze(str(path),self.cfg,self.store,'job',Mock())
        self.assertEqual(path.read_bytes(),original)
        return result,recorder,llm
    def test_whole_video_covers_last_partial_segment_and_full_audio(self):
        result,recorder,llm=self.analyze_mock()
        self.assertEqual(result['state'],'completed');self.assertEqual(recorder.transcribe.call_count,2)
        # The one-second final segment contains one unique target frame.
        self.assertEqual(result['coverage']['sampled_frames'],4);self.assertTrue(result['coverage']['audio_complete'])
        self.assertIn('这是第一段对白',llm.complete.call_args.args[0][-1]['content'])
        self.assertIn('raw_segments',llm.complete.call_args.args[0][-1]['content'])
        self.assertEqual(json.loads((space.folder('video')/'job/segment-0002.json').read_text(encoding='utf-8'))['end'],46)
    def test_missing_audio_never_claims_complete(self):
        result,_,_=self.analyze_mock(audio_fail=True)
        self.assertEqual(result['state'],'partial');self.assertFalse(result['coverage']['audio_complete'])
    def test_missing_visual_never_claims_complete(self):
        result,_,_=self.analyze_mock(visual_fail=True)
        self.assertEqual(result['state'],'partial');self.assertFalse(result['coverage']['visual_sampling_complete'])
    def test_long_video_not_truncated_silently(self):
        self.cfg.update({'video':{'max_minutes':1}},persist=False)
        with self.assertRaisesRegex(ValueError,'超过'):self.analyze_mock(duration=120)
    def test_cancel_stops_before_processing(self):
        video._CANCEL.set()
        with patch.object(video,'probe') as probe:
            with self.assertRaises(video.Cancelled):video.analyze('x.mp4',self.cfg,self.store,'job',Mock())
            probe.assert_not_called()
    def test_diary_retry_does_not_starve_other_life_tasks(self):
        self.store.set_state('kele_diary_attempt_'+str(space.now().date()-timedelta(days=1)),space.now().isoformat())
        engine=Mock(config=self.cfg,store=self.store,agent=self.agent)
        engine.paused_by_user.return_value=False;engine.is_quiet_now.return_value=False;engine.idle_hours.return_value=1
        with patch.object(life.threading,'Thread') as thread:
            life.tick(engine);self.assertTrue(thread.called)
        if life._BUSY.locked():life._BUSY.release()
    def test_life_pause_and_quiet_camera_gate(self):
        engine=Mock(config=self.cfg,store=self.store,agent=self.agent)
        engine.paused_by_user.return_value=True
        with patch.object(life.threading,'Thread') as thread:life.tick(engine);thread.assert_not_called()
    def test_voice_camera_stop_only_changes_new_settings(self):
        self.cfg.path.write_text('{"persona":{"name":"可乐"}}',encoding='utf-8');before=self.cfg.path.read_bytes()
        self.assertIn('关闭',life.chat_action('不要自己开摄像头',self.cfg,self.store,self.llm))
        self.assertFalse(self.cfg.get('life','autonomous_camera'));self.assertEqual(self.cfg.path.read_bytes(),before)
    def test_negated_creative_request_never_writes(self):
        with patch.object(life,'relax') as relax,patch.object(life,'write_diary') as diary:
            self.assertIsNone(life.chat_action('不用写故事',self.cfg,self.store,self.llm));relax.assert_not_called()
            self.assertIsNone(life.chat_action('不用写日记',self.cfg,self.store,self.llm));diary.assert_not_called()

if __name__=='__main__':unittest.main()
