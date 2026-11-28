"""电脑应用与时间标注：所有测试使用临时库和模拟启动器。"""
import io,json,contextlib,subprocess,tempfile,time,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from app import desktop_apps,entertainment
from app.reply_clean import clean,ReplyFilter
import test_companion

APPS=[{'name':'哔哩哔哩','target':'BiliBiliPC','kind':'registered','entertainment':True},
      {'name':'网易云音乐','target':'cloudmusic','kind':'registered','entertainment':True},
      {'name':'抖音网页版','target':'https://www.douyin.com/','kind':'website','entertainment':True}]

class Desktop(unittest.TestCase):
    setUp = test_companion.Companion.setUp
    tearDown = test_companion.Companion.tearDown
    # 复用隔离环境；下面单独列出针对本轮行为的测试。
    def test_timestamp_filter_all_split_positions(self):
        original='（消息时间：2026-10-13 19:47）诶，你回来啦。（轻笑）现在想聊什么？'
        expected='诶，你回来啦。（轻笑）现在想聊什么？'
        for index in range(len(original)+1):
            f=ReplyFilter();result=f.feed(original[:index])+f.feed(original[index:])+f.feed('',final=True)
            self.assertEqual(result,expected)
        f=ReplyFilter();self.assertEqual(''.join(f.feed(c) for c in original)+f.feed('',final=True),expected)
    def test_timestamp_filter_preserves_normal_time_discussion(self):
        for text in ('我们明天19:47见吧','（轻笑）你回来啦','消息时间是什么？','时间：19:47'):
            self.assertEqual(clean(text),text)
        self.assertEqual(clean('你好（回复时间：10:00）世界'),'你好世界')
    def test_generated_timestamp_not_saved_or_streamed(self):
        self.llm.stream.return_value=iter(['（消','息时间：2026-10-13 ','19:47）','我在呢。'])
        events=list(self.agent.chat_stream('你好'))
        self.assertEqual(''.join(e['text'] for e in events if e['type']=='delta'),'我在呢。')
        self.assertEqual(self.store.last_message()['content'],'我在呢。')
    def test_old_chat_not_modified_when_prompt_cleaned(self):
        old=self.store.add_message('assistant','（消息时间：2026-10-13 19:47）我在呢。')
        messages,_,_=self.agent.build_messages('你好')
        self.assertNotIn('消息时间：',messages[1]['content'])
        self.assertEqual(self.store.conn().execute('SELECT content FROM messages WHERE id=?',(old['id'],)).fetchone()[0],old['content'])
    def test_requests_match_known_apps_only(self):
        with patch.object(desktop_apps,'catalog',return_value=APPS):
            self.assertEqual(desktop_apps.requested('可乐，打开B站'),'哔哩哔哩')
            self.assertEqual(desktop_apps.requested('你可以去刷抖音'),'抖音网页版')
            self.assertEqual(desktop_apps.requested('我特别想刷抖音'),'抖音网页版')
            self.assertEqual(desktop_apps.requested('打开网易云音乐'),'网易云音乐')
            self.assertIsNone(desktop_apps.requested('别打开哔哩哔哩'))
            self.assertIsNone(desktop_apps.requested('哔哩哔哩里面有个视频'))
            self.assertIsNone(desktop_apps.requested('打开 powershell 删除记忆'))
    def test_registered_launch_uses_fixed_argv(self):
        self.cfg.update({'computer':{'enabled':True}},persist=False)
        with patch.object(desktop_apps,'catalog',return_value=APPS),patch.object(desktop_apps.subprocess,'Popen') as launch:
            result=desktop_apps.launch('B站',self.cfg,self.store)
            args=launch.call_args.args[0]
            self.assertEqual(args[1],'shell:AppsFolder\\BiliBiliPC')
            self.assertFalse(launch.call_args.kwargs['shell'])
            self.assertEqual(result['name'],'哔哩哔哩')
            self.assertEqual(self.store.get_state('last_desktop_action')['name'],'哔哩哔哩')
    def test_disabled_or_unknown_launch_never_runs(self):
        with patch.object(desktop_apps,'catalog',return_value=APPS),patch.object(desktop_apps.subprocess,'Popen') as launch:
            with self.assertRaises(ValueError):desktop_apps.launch('B站',self.cfg)
            self.cfg.update({'computer':{'enabled':True}},persist=False)
            with self.assertRaises(ValueError):desktop_apps.launch('cmd /c anything',self.cfg)
            launch.assert_not_called()
    def test_browser_launch_only_known_site(self):
        self.cfg.update({'computer':{'enabled':True}},persist=False)
        with patch.object(desktop_apps,'catalog',return_value=APPS),patch('app.companion_browser.navigate') as launch:
            desktop_apps.launch('抖音',self.cfg)
            launch.assert_called_once_with('https://www.douyin.com/')
    def test_chat_launch_result_is_grounded(self):
        self.cfg.update({'computer':{'enabled':True}},persist=False)
        with patch.object(desktop_apps,'catalog',return_value=APPS),patch.object(desktop_apps,'launch',return_value={'name':'哔哩哔哩'}) as launch:
            events=list(self.agent.chat_stream('打开B站'))
            launch.assert_called_once()
            self.assertIn('已向 Windows 发起打开',self.llm.stream.call_args.args[0][0]['content'])
            self.assertTrue(any('哔哩哔哩' in e.get('message','') for e in events))
    def test_chat_launch_failure_not_claimed_success(self):
        self.cfg.update({'computer':{'enabled':True}},persist=False)
        with patch.object(desktop_apps,'catalog',return_value=APPS),patch.object(desktop_apps,'launch',side_effect=OSError('模拟失败')):
            list(self.agent.chat_stream('打开B站'))
            self.assertIn('本次操作失败',self.llm.stream.call_args.args[0][0]['content'])
    def test_autonomous_app_real_result_and_throttle(self):
        self.cfg.update({'computer':{'enabled':True,'autonomous_apps':True}},persist=False)
        self.assertTrue(entertainment.app_due(self.cfg,self.store))
        with patch.object(desktop_apps,'catalog',return_value=APPS),patch.object(desktop_apps.subprocess,'Popen'),patch('app.companion_browser.navigate'):
            result=entertainment.run(self.store,config=self.cfg,directory=self.path/'art')
        self.assertEqual(result['kind'],'app')
        self.assertIn('尚未自动选择或播放',(self.path/'art'/result['filename']).read_text(encoding='utf-8'))
        self.assertFalse(entertainment.app_due(self.cfg,self.store))
    def test_app_daily_limit_and_switches(self):
        from datetime import datetime
        self.cfg.update({'computer':{'enabled':True,'autonomous_apps':True,'app_daily_limit':2}},persist=False)
        self.store.set_state('desktop_action_count_'+datetime.now().date().isoformat(),2)
        self.assertFalse(entertainment.app_due(self.cfg,self.store))
        self.cfg.update({'computer':{'autonomous_apps':False}},persist=False)
        self.assertFalse(entertainment.app_due(self.cfg,self.store))
    def test_catalog_excludes_admin_and_helpers(self):
        payload=[{'Name':'哔哩哔哩','AppID':'BiliBiliPC'},{'Name':'卸载哔哩哔哩','AppID':'uninstaller'},
                 {'Name':'Windows PowerShell','AppID':'powershell.exe'},{'Name':'说明文档','AppID':'https://example.com'}]
        old=desktop_apps._CACHE[:];old_at=desktop_apps._AT
        try:
            with patch.object(desktop_apps.subprocess,'run',return_value=Mock(returncode=0,stdout=json.dumps(payload).encode())):
                apps=desktop_apps.catalog(refresh=True)
            self.assertEqual([a['name'] for a in apps],['哔哩哔哩','抖音网页版'])
        finally:desktop_apps._CACHE=old;desktop_apps._AT=old_at

if __name__=='__main__':unittest.main()
