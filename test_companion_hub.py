"""陪伴升级验证：临时数据库/相册，不修改原人格、关系、聊天或记忆。"""
import base64,io,json,threading,unittest
from datetime import timedelta
from unittest.mock import Mock,patch
import test_companion
from app import companion_hub as hub,own_space as space,vision

class Hub(unittest.TestCase):
    def setUp(self):
        test_companion.Companion.setUp(self)
        self.root=patch.object(space,'ROOT',self.path/'hub-own');self.root.start()
    def tearDown(self):
        self.root.stop();test_companion.Companion.tearDown(self)
    def test_anchor_protects_original_persona_without_config_write(self):
        original=self.cfg.snapshot();anchor=hub.anchor(self.cfg,self.store)
        with self.assertRaises(ValueError):hub.protect_settings({'persona':{'name':'另一个人'}},self.cfg,self.store)
        self.assertEqual(original,self.cfg.snapshot());self.assertEqual(anchor['persona'],original['persona'])
        for value in (None,False,'',[],0):
            with self.assertRaises(ValueError):hub.protect_settings({'persona':value},self.cfg,self.store)
    def test_same_persona_fields_allowed_other_sections_untouched(self):
        hub.protect_settings({'persona':{'name':self.cfg.get('persona','name')},'llm':{'temperature':.7}},self.cfg,self.store)
    def test_relationship_override_not_reset_by_mode(self):
        self.store.set_state('stage_override','亲密');hub.anchor(self.cfg,self.store)
        hub.update_preferences({'mode':'play'})
        self.assertEqual(self.store.get_state('stage_override'),'亲密')
        with self.assertRaises(ValueError):hub.protect_stage('auto',self.cfg,self.store)
        hub.protect_stage('亲密',self.cfg,self.store)
    def test_preferences_reject_persona_injection(self):
        for patch_data in ({'persona':{}},{'mode':'变成人类'},{'theme':'<script>'},{'show_details':'true'}):
            with self.assertRaises(ValueError):hub.update_preferences(patch_data)
    def test_mode_keeps_base_and_changes_only_guidance(self):
        before=self.cfg.section('persona');hub.update_preferences({'mode':'listen','length':'short'})
        messages,_,_=self.agent.build_messages('今天很累')
        self.assertIn('先接住',messages[0]['content']);self.assertIn('一到三句',messages[0]['content']);self.assertEqual(before,self.cfg.section('persona'))
    def test_full_archive_paginates_without_loss(self):
        messages=[self.store.add_message('user',f'第{i}条珍贵聊天') for i in range(9)]
        result=hub.search(self.store,limit=4);self.assertTrue(result['has_more'])
        earlier=hub.search(self.store,before=result['next_before'],limit=4)
        ids={m['id'] for m in result['messages']+earlier['messages']}
        self.assertEqual(len(ids),8);self.assertEqual(self.store.count_messages(),9)
        self.assertTrue(all(self.store.get_message(m['id'])['content']==m['content'] for m in messages))
    def test_search_treats_sql_and_wildcards_literally(self):
        self.store.add_message('user','今天喝了100%的汽水')
        self.store.add_message('user','别的聊天')
        self.assertEqual(len(hub.search(self.store,'100%')['messages']),1)
        self.assertEqual(len(hub.search(self.store,"%' OR 1=1 --")['messages']),0)
    def test_bookmark_snapshot_never_changes_original(self):
        message=self.store.add_message('assistant','我记得你说的话。');original=self.store.get_message(message['id'])
        hub.bookmark(self.store,message['id']);self.assertEqual(hub.bookmarks()[0]['message'],original)
        hub.bookmark(self.store,message['id'],False);self.assertEqual(hub.bookmarks(),[])
        self.assertEqual(self.store.get_message(message['id']),original)
        hub.bookmark(self.store,message['id']);self.assertEqual(len(hub.bookmarks()),1)
    def test_invalid_bookmark_does_not_create_fake_message(self):
        with self.assertRaises(ValueError):hub.bookmark(self.store,999)
        self.assertEqual(self.store.count_messages(),0)
    def image(self):
        from PIL import Image
        buffer=io.BytesIO();Image.new('RGB',(120,90),(240,150,150)).save(buffer,format='PNG')
        return buffer.getvalue()
    def test_shared_image_sanitized_and_recorded_separately(self):
        raw=self.image();original=self.path/'原图.png';original.write_bytes(raw)
        result=hub.upload_photo(base64.b64encode(raw).decode(),'今天的照片')
        data,meta=hub.photo(result['id']);self.assertTrue(data.startswith(b'\xff\xd8'))
        self.assertEqual(original.read_bytes(),raw);self.assertEqual(meta['label'],'今天的照片')
        self.assertEqual(self.store.count_messages(),0)
    def test_photo_invalid_data_and_path_rejected(self):
        for data in ('not-base64','YQ=='):
            with self.assertRaises(ValueError):hub.upload_photo(data)
        with self.assertRaises(ValueError):hub.photo('../config.json')
    def test_photo_association_preserves_chat_text(self):
        p=hub.upload_photo(base64.b64encode(self.image()).decode());m=self.store.add_message('user','看看这张图片')
        hub.attach_message(m['id'],p['id']);self.assertEqual(hub.photo_messages()[str(m['id'])],p['id'])
        self.assertEqual(self.store.get_message(m['id'])['content'],'看看这张图片')
    def test_attachment_stream_does_not_open_camera(self):
        with patch.object(vision,'stream_reply',return_value=iter(['图片是粉色。'])) as stream,patch.object(vision,'grab') as camera:
            list(self.agent.chat_stream('看看我',image_data=b'jpeg'))
        camera.assert_not_called();self.assertEqual(stream.call_args.kwargs['source'],'attachment')
    def test_attachment_vision_has_correct_origin(self):
        self.cfg.update({'llm':{'vision_api_key':'test','vision_base_url':'https://example.invalid/v1'}},persist=False)
        with patch('app.llm.LLM') as llm:
            llm.return_value.stream.return_value=iter(['图片'])
            list(vision.stream_reply(self.cfg,[{'role':'system','content':'可乐'},{'role':'user','content':'照片'}],b'jpeg',source='attachment'))
            self.assertIn('用户主动分享的图片',llm.return_value.stream.call_args.args[0][0]['content'])
    def test_stop_reply_preserves_generated_part(self):
        stop=threading.Event();self.llm.stream.return_value=iter(['已经说出的部分。','后面的部分'])
        events=[]
        for event in self.agent.chat_stream('和我聊聊',cancel=stop):
            events.append(event)
            if event['type']=='delta':stop.set()
        final=next(e for e in events if e['type']=='done')
        self.assertEqual(final['message']['content'],'已经说出的部分。');self.assertEqual(self.store.count_messages(),2)
    def test_stop_before_text_saved_as_stopped(self):
        stop=threading.Event();stop.set();self.llm.stream.return_value=iter(['不应输出'])
        events=list(self.agent.chat_stream('和我聊聊',cancel=stop))
        final=next(e for e in events if e['type']=='done');self.assertIn('已停止',final['message']['content'])
    def test_focus_start_finish_keeps_history(self):
        task=hub.focus_start(25)
        with self.assertRaises(ValueError):hub.focus_start(15)
        hub.set_value('focus',{**task,'ends_at':(space.now()-timedelta(seconds=1)).isoformat()})
        engine=Mock(store=self.store);hub.tick(engine)
        self.assertEqual(hub.get('focus')['state'],'completed');engine.broadcaster.assert_called_once()
        conn=hub.database();self.assertEqual(conn.execute('SELECT COUNT(*) FROM events').fetchone()[0],2);conn.close()
    def test_focus_invalid_length_rejected(self):
        for minutes in (-1,0,121):
            with self.assertRaises(ValueError):hub.focus_start(minutes)
    def test_focus_completes_when_proactive_disabled_or_paused(self):
        from app.proactive import ProactiveEngine
        for disabled in (True,False):
            self.cfg.update({'proactive':{'enabled':not disabled}},persist=False)
            self.store.set_state('proactive_paused',not disabled)
            task=hub.focus_start(1)
            hub.set_value('focus',{**task,'ends_at':(space.now()-timedelta(seconds=1)).isoformat()})
            engine=ProactiveEngine(self.cfg,self.store,self.agent)
            engine.tick()
            self.assertEqual(hub.get('focus')['state'],'completed')
    def test_web_voice_suppresses_autonomous_camera(self):
        from app import life
        from app.util_time import iso,now
        self.cfg.update({'life':{'autonomous_camera':True}},persist=False)
        self.store.set_state('hub_voice_until',iso(now()+timedelta(seconds=80)))
        self.assertFalse(life.camera_due(self.cfg,self.store))
        self.store.set_state('hub_voice_until',iso(now()-timedelta(seconds=1)))
        self.assertTrue(life.camera_due(self.cfg,self.store))
    def test_voice_and_focus_pause_background_interruptions(self):
        from app.proactive import ProactiveEngine
        from app.util_time import iso,now
        engine=ProactiveEngine(self.cfg,self.store,self.agent)
        self.store.set_state('hub_voice_until',iso(now()+timedelta(seconds=80)))
        with patch.object(engine,'evaluate_and_consume') as evaluate,patch('app.life.tick') as life:
            self.assertFalse(engine.tick()['sent']);evaluate.assert_not_called();life.assert_not_called()
            self.store.set_state('hub_voice_until',None);hub.focus_start(25)
            self.assertFalse(engine.tick()['sent']);evaluate.assert_not_called();life.assert_not_called()
    def test_focus_cancellation_not_claimed_completed(self):
        hub.focus_start(25);self.assertEqual(hub.focus_finish(cancel=True)['state'],'cancelled')
    def test_overview_reports_real_identity_counts(self):
        data=hub.overview(self.cfg,self.store,self.agent)
        self.assertTrue(data['identity']['preserved']);self.assertEqual(data['stats']['messages'],0)
        self.cfg.update({'persona':{'name':'被改了'}},persist=False)
        self.assertFalse(hub.overview(self.cfg,self.store,self.agent)['identity']['preserved'])
    def test_transcribe_rejects_invalid_before_decoding(self):
        with patch('subprocess.run') as decode:
            with self.assertRaises(ValueError):hub.speech_to_text(self.cfg,'bad','audio/webm')
            decode.assert_not_called()

if __name__=='__main__':unittest.main()
