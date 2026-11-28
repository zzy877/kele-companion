"""临时视频源和数据库；设备与远端服务用明确替身。"""
import json,subprocess,sys,threading,time,unittest
from unittest.mock import Mock,patch
import test_companion
from app import video_understanding as video,video_library as library,own_space as space,vision

class VideoUpgrade(unittest.TestCase):
    setUp=test_companion.Companion.setUp
    def tearDown(self):
        video._CANCEL.clear();test_companion.Companion.tearDown(self)

    def setup_video(self,count=3):
        self.job='a'*32
        task={'id':self.job,'title':'真实分段测试','state':'partial','progress':55,'source':'sk-private-source'}
        self.store.set_state('kele_video_job',task);library.record(task)
        directory=space.folder('video')/self.job;directory.mkdir()
        for i in range(count):
            item={'start':i*45,'end':(i+1)*45,'speech':f'第{i}段实际对白。','visual':f'第{i}段取样有蓝色方块。','errors':[]}
            (directory/f'segment-{i+1:04}.json').write_text(json.dumps(item,ensure_ascii=False),encoding='utf-8')
        return directory

    def test_saved_timeline_keeps_partial_and_time_boundaries(self):
        self.setup_video()
        self.assertEqual(library.timeline(self.store,self.job,at=44)['items'][0]['start'],0)
        self.assertEqual(library.timeline(self.store,self.job,at=45)['items'][0]['start'],45)
        self.assertEqual(library.timeline(self.store,self.job,at=135)['items'],[])
        self.assertEqual(library.timeline(self.store,self.job)['task']['state'],'partial')

    def test_task_history_append_only_and_dedup_same_payload(self):
        self.setup_video();task=self.store.get_state('kele_video_job');library.record(task)
        library.record({**task,'state':'cancelled','progress':55});latest=library.history(self.store)[0]
        self.assertEqual(latest['state'],'cancelled')
        conn=library.database()
        try:self.assertEqual(conn.execute('SELECT COUNT(*) FROM video_versions').fetchone()[0],2)
        finally:conn.close()

    def test_source_and_untrusted_error_not_returned(self):
        self.setup_video();library.record({**self.store.get_state('kele_video_job'),'error':'sk-secret'})
        result=json.dumps(library.overview(self.store,self.cfg),ensure_ascii=False)
        self.assertNotIn('sk-private',result);self.assertNotIn('sk-secret',result)

    def test_legacy_current_metadata_can_read_saved_files(self):
        self.setup_video();legacy={**self.store.get_state('kele_video_job'),'id':'b'*32}
        self.store.set_state('kele_video_job',legacy);directory=space.folder('video')/legacy['id'];directory.mkdir()
        (directory/'segment-0001.json').write_text(json.dumps({'start':0,'end':1,'speech':'旧原话'}),encoding='utf-8')
        self.assertEqual(library.timeline(self.store,legacy['id'])['items'][0]['speech'],'旧原话')

    def test_timeline_pagination_no_overlap(self):
        self.setup_video(12);first=library.timeline(self.store,self.job);second=library.timeline(self.store,self.job,first['next_offset'])
        self.assertEqual((len(first['items']),len(second['items'])),(8,4))
        self.assertEqual(second['items'][0]['start'],360);self.assertIsNone(second['next_offset'])

    def test_invalid_paths_boolean_time_and_unknown_job_rejected(self):
        self.setup_video()
        for identifier in ('../a','C:/a',True,'b'*32):
            with self.assertRaises(ValueError):library.timeline(self.store,identifier)
        for at in (True,-1,7201,1.5,'1'):
            with self.assertRaises(ValueError):library.timeline(self.store,self.job,at=at)

    def test_malformed_segment_does_not_hide_valid_original(self):
        directory=self.setup_video();original=(directory/'segment-0001.json').read_bytes()
        (directory/'segment-0004.json').write_text('{broken',encoding='utf-8')
        (directory/'segment-0005.json').write_text(json.dumps({'start':True,'end':5}),encoding='utf-8')
        self.assertEqual(library.timeline(self.store,self.job)['total'],3)
        self.assertEqual((directory/'segment-0001.json').read_bytes(),original)

    def test_time_question_uses_original_segment_and_reports_range(self):
        self.setup_video();reply=library.chat_reply('视频45秒说了什么？',self.store)
        self.assertIn('45到90秒',reply);self.assertIn('第1段实际对白',reply);self.assertIn('不能当成逐秒',reply)
        self.assertIn('第1段实际对白',library.context('视频1分0秒说了什么',self.store))

    def test_no_record_never_fabricates_answer(self):
        self.assertIn('没有',library.chat_reply('视频45秒说了什么',self.store))
        self.setup_video();self.assertIn('先不猜',library.chat_reply('视频600秒说了什么',self.store))

    def test_quoted_time_question_is_not_local_command(self):
        for text in ('他说“视频45秒说了什么”','比如视频45秒说了什么','不要告诉我视频45秒说了什么'):
            self.assertIsNone(library.chat_reply(text,self.store))

    def test_chat_time_route_does_not_call_model_or_mark_watched(self):
        self.setup_video();result=self.agent.chat('视频45秒说了什么？')
        self.assertEqual(result['message']['source'],'grounded_reply');self.llm.stream.assert_not_called()
        self.assertEqual(self.store.get_state('kele_video_job')['state'],'partial')

    def test_camera_own_work_quotes_and_hypothesis_do_not_capture(self):
        for text in ('看看我写的代码','看看我的作业','看我画的图','他说看看我','如果让你看看我呢','不要看看我','你看我像傻子吗','你看我说得对不对'):
            self.assertFalse(vision.is_look_request(text),text)
        for text in ('看看我','可乐，看看我','你能看见我吗','看看我这边','看看我在干什么','你看看我现在在干嘛'):
            self.assertTrue(vision.is_look_request(text),text)
        with patch.object(vision,'grab') as grab:self.agent.chat('看看我写的代码');grab.assert_not_called()

    def test_video_negated_stop_and_quoted_analysis_do_not_execute(self):
        for text in ('不要停止视频分析','别取消视频理解','他说“分析这个视频”','如果分析这段视频呢'):
            self.assertIsNone(video.intent(text))
        self.assertEqual(video.intent('停止视频分析'),'stop')

    def test_audio_visual_are_concurrent_not_sequential(self):
        self.cfg.update({'video':{'enabled':True},'computer':{'enabled':True}},persist=False);video._CANCEL.clear()
        source=self.path/'原视频.mp4';source.write_bytes(b'original');barrier=threading.Barrier(2)
        def audio(*args):barrier.wait(timeout=2);return '原对白',[],True
        def visual(*args):barrier.wait(timeout=2);return '原画面',[],True,3
        llm=Mock();llm.complete.return_value='依据片段总结。';progress=Mock()
        with patch.object(video,'probe',return_value=(45,True,True)),patch.object(video,'tools',return_value=('ffmpeg','probe')),patch.object(video,'analyze_audio',side_effect=audio),patch.object(video,'analyze_visual',side_effect=visual),patch('app.llm.LLM',return_value=llm):
            result=video.analyze(str(source),self.cfg,self.store,'c'*32,progress)
        self.assertEqual(result['state'],'completed');self.assertEqual(source.read_bytes(),b'original')
        previews=[c.kwargs['preview'] for c in progress.call_args_list if 'preview' in c.kwargs]
        self.assertEqual(previews[0]['speech'],'原对白')
        self.assertEqual(json.loads((space.folder('video')/('c'*32)/'segment-0001.json').read_text(encoding='utf-8'))['visual'],'原画面')

    def test_audio_failure_keeps_visual_and_partial_coverage(self):
        self.cfg.update({'video':{'enabled':True},'computer':{'enabled':True}},persist=False);video._CANCEL.clear()
        source=self.path/'原视频.mp4';source.write_bytes(b'original');llm=Mock();llm.complete.return_value='部分分析。'
        with patch.object(video,'probe',return_value=(1,True,True)),patch.object(video,'tools',return_value=('ffmpeg','probe')),patch.object(video,'analyze_audio',return_value=('', ['音轨失败'],False)),patch.object(video,'analyze_visual',return_value=('取样可见',[],True,3)),patch('app.llm.LLM',return_value=llm):
            result=video.analyze(str(source),self.cfg,self.store,'d'*32,Mock())
        self.assertEqual(result['state'],'partial');self.assertFalse(result['coverage']['audio_complete']);self.assertTrue(result['coverage']['visual_sampling_complete'])

    def test_stop_during_summary_cannot_save_completed_report(self):
        self.cfg.update({'video':{'enabled':True},'computer':{'enabled':True}},persist=False);video._CANCEL.clear()
        source=self.path/'原视频.mp4';source.write_bytes(b'original');llm=Mock()
        def summary(*args,**kwargs):video._CANCEL.set();return '不能登记完成'
        llm.complete.side_effect=summary
        with patch.object(video,'probe',return_value=(1,False,True)),patch.object(video,'tools',return_value=('ffmpeg','probe')),patch.object(video,'analyze_visual',return_value=('取样可见',[],True,3)),patch('app.llm.LLM',return_value=llm):
            with self.assertRaises(video.Cancelled):video.analyze(str(source),self.cfg,self.store,'e'*32,Mock())
        self.assertTrue((space.folder('video')/('e'*32)/'segment-0001.json').exists())
        self.assertFalse(any(p.name.endswith('.md') for p in space.folder('video').iterdir()))

    def test_cancel_local_process_kills_worker_and_returns_promptly(self):
        video._CANCEL.clear();timer=threading.Timer(.2,video._CANCEL.set);timer.start();started=time.monotonic()
        try:
            with self.assertRaises(video.Cancelled):video.run([sys.executable,'-c','import time; time.sleep(10)'],timeout=20)
        finally:timer.cancel();timer.join();video._CANCEL.clear()
        self.assertLess(time.monotonic()-started,3)

    def test_real_process_output_and_timeout(self):
        video._CANCEL.clear();self.assertEqual(video.run([sys.executable,'-c','print(123)']).strip(),b'123')
        with self.assertRaises(subprocess.TimeoutExpired):video.run([sys.executable,'-c','import time; time.sleep(10)'],timeout=.15)

if __name__=='__main__':unittest.main()
