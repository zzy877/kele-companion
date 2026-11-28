"""应用内容控制测试：临时库、模拟窗口和网页，不采集真实桌面。"""
import base64,contextlib,json,unittest
from unittest.mock import Mock,patch
import test_companion
from app import computer_control as cc,companion_browser as cb,entertainment,vision

def sample():
    return {'app':'哔哩哔哩','title':'熊出没搜索','url':'https://search.bilibili.com/all?keyword=test',
            'text':'熊出没 第一集 科普动画','source':'companion_browser',
            'links':[{'title':'熊出没 第一集','url':'https://www.bilibili.com/video/BVtest'}],
            'image':base64.b64encode(b'jpeg').decode(),'video':None}

class Computer(unittest.TestCase):
    setUp=test_companion.Companion.setUp
    tearDown=test_companion.Companion.tearDown
    def enable(self):self.cfg.update({'computer':{'enabled':True,'observe_windows':True,'control_entertainment':True,'autonomous_content':True}},persist=False)
    def test_user_example_search_and_observe(self):
        self.assertEqual(cc.intent('你在哔哩哔哩里面搜一下《熊出没》吧。')['query'],'熊出没')
        self.assertEqual(cc.intent('你能看见现在哔哩哔哩里面界面是什么吗？')['action'],'observe')
        self.assertIsNone(cc.intent('看看我'))
        self.assertIsNone(cc.intent('别看我屏幕'))
    def test_negation_commands_are_not_executed(self):
        for text in ('别搜熊出没','不要打开第一个视频','不用读屏幕','不要暂停播放'):
            self.assertIsNone(cc.intent(text))
    def test_followup_platform_and_controls(self):
        self.store.set_state('last_computer_observation',{'app':'抖音网页版'})
        self.assertEqual(cc.intent('搜一下自然风景',self.store)['app'],'抖音网页版')
        for text,action in [('打开第二个视频','open_result'),('继续播放','play'),('暂停播放','pause'),('往下翻','scroll'),('下一条','next')]:
            self.assertEqual(cc.intent(text,self.store)['action'],action)
    def test_url_allowlist(self):
        for url in ('https://www.bilibili.com/video/BVtest','https://search.bilibili.com/all?keyword=a','https://www.douyin.com/search/a'):
            self.assertTrue(cb.allowed(url))
        for url in ('file:///C:/data','javascript:alert(1)','https://bilibili.com.evil.com','http://localhost:8722','https://user:pw@www.bilibili.com','https://www.bilibili.com:4433','https://www.bilibili.com:invalid','https://['):
            self.assertFalse(cb.allowed(url))
    def test_platform_mismatch_never_controls_other_site(self):
        self.enable()
        with patch.object(cb,'read',return_value=sample()),patch.object(cb,'control') as control,patch.object(cb,'open_result') as opening:
            for action in ('play','open_result'):
                with self.assertRaisesRegex(ValueError,'另一个平台'):
                    cc.execute({'action':action,'app':'YouTube'},self.cfg,self.store)
            control.assert_not_called();opening.assert_not_called()
    def test_autonomous_open_is_muted_before_navigation(self):
        self.enable()
        result={'observation':sample(),'image':b'jpeg','note':'真实结果'}
        result['observation']['results']=cb.content_links(result['observation'])
        result['observation']['video']={'paused':True,'current_time':0}
        with patch.object(cc,'execute',return_value=result) as execute,patch('time.sleep'):
            cc.autonomous(self.cfg,self.store)
        calls=[call.args[0] for call in execute.call_args_list]
        self.assertTrue(next(c for c in calls if c['action']=='open_result')['muted'])
        self.assertTrue(next(c for c in calls if c['action']=='play')['muted'])
    def test_navigation_mute_cleans_up_after_failure(self):
        client=Mock();client.call.return_value={'identifier':'script-id'}
        with self.assertRaisesRegex(ValueError,'navigation failed'):
            with cb.navigation_mute(client,True):raise ValueError('navigation failed')
        self.assertEqual(client.call.call_args_list[-1].args,('Page.removeScriptToEvaluateOnNewDocument',{'identifier':'script-id'}))
        self.assertIn('disconnect',client.evaluate.call_args.args[0])
    def test_content_links_not_ads_accounts_or_html(self):
        item=sample();item['links'] += [{'title':'大会员','url':'https://www.bilibili.com/bangumi/play/ep1'},
                 {'title':'1','url':'https://www.bilibili.com/video/BVtest2'},
                 {'title':'投稿','url':'https://www.bilibili.com/upload'},
                 {'title':'evil','url':'https://evil.example/video/x'},
                 {'title':'<em>熊出没</em> 动画','url':'https://www.bilibili.com/video/BVother'}]
        links=cb.content_links(item)
        self.assertEqual(len(links),2);self.assertEqual(links[-1]['title'],'熊出没 动画')
    def test_disabled_read_never_starts_window_or_browser(self):
        with patch.object(cc,'native_observation') as native,patch.object(cb,'read') as browser:
            with self.assertRaises(ValueError):cc.execute({'action':'observe'},self.cfg,self.store)
            native.assert_not_called();browser.assert_not_called()
    def test_control_switch_does_not_disable_read(self):
        self.enable();self.cfg.update({'computer':{'control_entertainment':False}},persist=False)
        with patch.object(cc,'native_observation',return_value=sample()):
            result=cc.execute({'action':'observe','app':'哔哩哔哩'},self.cfg,self.store)
            self.assertEqual(result['image'],b'jpeg')
            with self.assertRaises(ValueError):cc.execute({'action':'search','query':'熊出没'},self.cfg,self.store)
    def test_search_records_only_observation_not_screenshot(self):
        self.enable();self.store.add_message('user','我们的原聊天');self.store.upsert_memory('profile','我们的记忆')
        with patch.object(cb,'search',return_value=sample()),patch.object(cb,'read',return_value=sample()):
            result=cc.execute({'action':'search','app':'哔哩哔哩','query':'熊出没'},self.cfg,self.store)
        state=self.store.get_state('last_computer_observation')
        self.assertNotIn('image',state);self.assertNotIn('links',state)
        self.assertEqual(len(state['results']),1);self.assertIn('不可信',result['note'])
        self.assertEqual(self.store.last_message()['content'],'我们的原聊天')
        self.assertEqual(self.store.conn().execute('SELECT COUNT(*) FROM memories').fetchone()[0],1)
    def test_native_failure_falls_back_honestly(self):
        self.enable()
        with patch.object(cc,'native_observation',side_effect=ValueError('无窗口')),patch.object(cb,'navigate',return_value=sample()) as nav,patch.object(cb,'read',return_value=sample()):
            result=cc.execute({'action':'observe','app':'哔哩哔哩'},self.cfg,self.store)
            nav.assert_called_once_with('https://www.bilibili.com/')
            self.assertEqual(result['observation']['fallback'],'无窗口')
    def test_native_only_does_not_open_another_window(self):
        self.enable()
        with patch.object(cc,'native_observation',side_effect=ValueError('无窗口')),patch.object(cb,'navigate') as nav:
            with self.assertRaises(ValueError):cc.execute({'action':'observe','app':'哔哩哔哩','native_only':True},self.cfg,self.store)
            nav.assert_not_called()
    def test_browser_followup_reads_current_result(self):
        self.enable();self.store.set_state('last_computer_observation',sample())
        with patch.object(cc,'native_observation') as native,patch.object(cb,'read',return_value=sample()):
            cc.execute({'action':'observe','app':'哔哩哔哩'},self.cfg,self.store)
            native.assert_not_called()
    def test_chat_uses_real_desktop_image_one_visual_request(self):
        self.enable()
        result={'observation':sample(),'image':b'jpeg','note':'实际页面：熊出没'}
        with patch.object(cc,'execute',return_value=result) as execute,patch('app.agent.vision_mod.stream_reply',return_value=iter(['我看到熊出没啦。'])) as stream,patch('app.agent.vision_mod.grab') as camera:
            events=list(self.agent.chat_stream('看看哔哩哔哩界面'))
        execute.assert_called_once();camera.assert_not_called();self.llm.stream.assert_not_called()
        self.assertEqual(stream.call_args.kwargs['source'],'desktop')
        self.assertIn('实际页面',stream.call_args.args[1][0]['content'])
        self.assertTrue(any(e['type']=='ack' for e in events))
    def test_chat_operation_failure_does_not_claim_permanent_inability(self):
        self.enable()
        with patch.object(cc,'execute',side_effect=ValueError('网页没加载')):
            list(self.agent.chat_stream('搜一下熊出没'))
        prompt=self.llm.stream.call_args.args[0][0]['content']
        self.assertIn('本次操作失败',prompt);self.assertIn('永久没有',prompt)
    def test_desktop_vision_not_mistaken_for_camera(self):
        self.cfg.update({'llm':{'vision_api_key':'test','vision_base_url':'https://example.invalid/v1'}},persist=False)
        messages=[{'role':'system','content':'可乐'},{'role':'user','content':'看一下界面'}]
        with patch('app.llm.LLM') as llm:
            llm.return_value.stream.return_value=iter(['看到了'])
            list(vision.stream_reply(self.cfg,messages,b'jpeg',source='desktop'))
            self.assertIn('不是摄像头照片',llm.return_value.stream.call_args.args[0][0]['content'])
    def test_autonomous_permission_and_quota(self):
        self.enable();self.cfg.update({'computer':{'autonomous_content':False}},persist=False)
        with patch.object(cc,'execute') as execute:
            with self.assertRaises(ValueError):cc.autonomous(self.cfg,self.store)
            execute.assert_not_called()
        self.cfg.update({'computer':{'autonomous_content':True}},persist=False)
        from datetime import datetime
        self.store.set_state('computer_observations_'+datetime.now().date().isoformat(),100)
        with self.assertRaises(ValueError):cc.autonomous(self.cfg,self.store)
    def test_browse_artifact_and_journal_grounded(self):
        self.enable()
        result={'observation':sample(),'image':b'jpeg','note':'实际看到的界面'}
        with patch.object(cc,'autonomous',return_value=result),patch.object(vision,'stream_reply',return_value=iter(['画面中有动画角色。'])):
            item=entertainment.run(self.store,kind='browse',config=self.cfg,directory=self.path/'art')
        self.assertEqual(item['kind'],'browse')
        self.assertIn('未确认视频播放',item['summary'])
        self.assertIn('实际看到',self.store.get_state('her_notes_history'))

if __name__=='__main__':unittest.main()
