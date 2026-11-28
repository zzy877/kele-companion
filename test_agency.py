"""新增电脑只读边界、自主调度与真实小游戏回归；不触碰真实资料。"""
import hashlib
import json
import unittest
from datetime import timedelta
from unittest.mock import Mock, patch
from app import agency as a, studio, desktop_readonly as ro, own_space as space, life, desktop_apps, computer_control
from app.proactive import ProactiveEngine
import test_companion


class Agency(unittest.TestCase):
    setUp = test_companion.Companion.setUp
    tearDown = test_companion.Companion.tearDown

    def enable(self):
        self.cfg.update({'computer': {'enabled': True}, 'life': {'enabled': True, 'creative_activities': True}}, persist=False)

    def test_independent_permissions_do_not_modify_originals(self):
        original = self.cfg.snapshot()
        self.store.add_message('user', '宝贵原文')
        a.update_permissions({'read_windows': False, 'daily_limit': 7})
        self.assertEqual(self.cfg.snapshot(), original)
        self.assertEqual(self.store.recent_messages()[0]['content'], '宝贵原文')
        self.assertFalse(a.allowed('read_windows'))
        self.assertEqual(a.actions()[0]['data']['changes']['daily_limit'], 7)

    def test_validation_atomic(self):
        before = a.permissions()
        for patch_value in ({'paused': 'false'}, {'daily_limit': 300}, {'interval_minutes': 1}, {'shell': True}, {'daily_limit': True}):
            with self.assertRaises(ValueError): a.update_permissions(patch_value)
        self.assertEqual(a.permissions(), before)

    def test_emergency_pause_blocks_native_and_browser_before_side_effects(self):
        self.enable()
        a.update_permissions({'paused': True})
        with patch.object(desktop_apps, 'match') as match, patch.object(computer_control.companion_browser, 'search') as search:
            with self.assertRaises(ValueError): desktop_apps.launch('画图', self.cfg, self.store)
            with self.assertRaises(ValueError): computer_control.execute({'action': 'search', 'query': '天空'}, self.cfg, self.store)
            match.assert_not_called(); search.assert_not_called()
        self.assertFalse(life.camera_due(self.cfg, self.store))

    def test_text_reads_exactly_without_modifying_file(self):
        self.enable()
        path = self.path/'原文.md'; path.write_text('不能修改的原文\n你好可乐', encoding='utf-8')
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        item = ro.text_file(self.cfg, str(path))
        self.assertEqual(item['text'], path.read_bytes().decode('utf-8'))
        self.assertTrue(item['readonly']); self.assertFalse(item['truncated'])
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)

    def test_text_rejects_config_secrets_binary_and_network(self):
        self.enable()
        for filename in ('config.json', '.env', 'passwords.txt', 'secret.txt', 'program.exe', '凭据密码.md'):
            path = self.path/filename; path.write_text('sensitive', encoding='utf-8')
            with self.assertRaises(ValueError, msg=filename): ro.text_file(self.cfg, str(path))
        with self.assertRaises(ValueError): ro.text_file(self.cfg, r'\\server\share\readme.txt')
        a.update_permissions({'read_text_files': False})
        with self.assertRaises(ValueError): ro.text_file(self.cfg, str(self.path/'ordinary.txt'))

    def test_large_text_coverage_and_size_bound(self):
        self.enable(); p = self.path/'普通笔记.md'; p.write_text('读' * 17000, encoding='utf-8')
        item = ro.text_file(self.cfg, str(p)); self.assertTrue(item['truncated']); self.assertEqual(len(item['text']), 16000)
        p.write_bytes(b'x' * 256001)
        with self.assertRaises(ValueError): ro.text_file(self.cfg, str(p))

    def test_window_selection_identity_and_permission(self):
        self.enable()
        image = {'observation': {'title': 'Test', 'text': 'hello', 'image': 'aGk='}}
        with patch.object(ro, 'worker', return_value=image) as worker:
            result = ro.observe(self.cfg, self.store, 12, 34, 'Test')
            self.assertEqual(worker.call_args.args[0]['selection'], {'handle': 12, 'pid': 34, 'title': 'Test'})
            self.assertEqual(result['image'], b'hi'); self.assertNotIn('image', result['observation'])
        a.update_permissions({'read_windows': False})
        with patch.object(ro, 'worker') as worker:
            with self.assertRaises(ValueError): ro.windows(self.cfg)
            worker.assert_not_called()

    def test_window_controls_are_bounded_and_paused_before_calls(self):
        self.enable()
        with patch.object(ro,'worker',return_value={'result':{'action':'minimize','requested':True}}) as worker:
            result=ro.control(self.cfg,12,34,'Test','minimize');self.assertTrue(result['requested'])
            self.assertEqual(worker.call_args.args[0]['action'],'minimize')
        for action in ('click','type','delete','shell'):
            with self.assertRaises(ValueError):ro.control(self.cfg,12,34,'Test',action)
        a.update_permissions({'manage_windows':False})
        with patch.object(ro,'worker') as worker:
            with self.assertRaises(ValueError):ro.control(self.cfg,12,34,'Test','focus')
            worker.assert_not_called()

    def test_manual_activities_work_with_autonomous_disabled(self):
        a.update_permissions({'autonomous':False})
        self.assertTrue(a.run(self.cfg,self.store,self.llm,'rest'))
        with self.assertRaises(ValueError):a.run(self.cfg,self.store,self.llm,'rest',autonomous=True)

    def test_read_utf16_and_gb18030(self):
        self.enable();path=self.path/'中文笔记.txt'
        for encoding in ('utf-16','gb18030'):
            path.write_bytes('可乐中文笔记'.encode(encoding));self.assertEqual(ro.text_file(self.cfg,str(path))['text'],'可乐中文笔记')

    def test_conversation_without_life_request_does_not_inject_activity(self):
        a.audit('garden','completed',{'summary':'数字花园冒芽了'})
        self.assertNotIn('数字花园冒芽了',a.prompt('今天我累了，陪我聊两句'))
        self.assertIn('数字花园冒芽了',a.prompt('你的花园怎么样了'))

    def test_open_work_copies_and_no_shell(self):
        self.enable(); artifact = space.create('activities', '原作品', '# 作品')
        original = space.read('activities', artifact['filename'])[0]
        with patch.object(ro.subprocess, 'Popen') as start:
            result = ro.open_work(self.cfg, 'activities', artifact['filename'])
            self.assertFalse(start.call_args.kwargs['shell'])
            self.assertNotEqual(result['artifact']['filename'], artifact['filename'])
        self.assertEqual(space.read('activities', artifact['filename'])[0], original)
        with self.assertRaises(ValueError): ro.open_work(self.cfg, 'activities', '../../config.json')

    def test_conservative_chat_intents(self):
        self.enable()
        with patch.object(ro, 'text_file', return_value={'text': 'hi'}) as reader:
            self.assertIsNone(ro.chat_action('不要读取文件 C:\\notes.txt', self.cfg, self.store))
            self.assertIsNone(ro.chat_action('如果我让你读取文件会怎样', self.cfg, self.store))
            self.assertTrue(ro.chat_action('读一下文件：C:\\notes.txt', self.cfg, self.store))
            reader.assert_called_once()

    def test_text_chat_uses_fresh_result_without_triggering_camera(self):
        from app import vision
        self.enable();path=self.path/'普通文本.md';path.write_text('可乐读到的原文',encoding='utf-8')
        with patch.object(vision,'grab') as camera:
            events=list(self.agent.chat_stream('读一下文件：'+str(path)))
            camera.assert_not_called()
        self.assertTrue(any(e['type']=='done' for e in events))
        payload=self.llm.stream.call_args.args[0]
        self.assertIn('可乐读到的原文',payload[-1]['content'])
        self.assertIn('readonly_result',payload[-1]['content'])

    def test_garden_daily_progress_and_append_history(self):
        first = studio.tend_garden()
        self.assertEqual(first['garden']['plants'][0]['stage'], 1)
        with self.assertRaises(ValueError): studio.tend_garden()
        later = space.now()+timedelta(minutes=21)
        with patch.object(space, 'now', return_value=later):
            second = studio.tend_garden()
        self.assertEqual(second['garden']['plants'][0]['stage'], 1)
        conn=a.database(); self.assertEqual(conn.execute("SELECT COUNT(*) FROM states WHERE kind='garden'").fetchone()[0], 2); conn.close()

    def test_garden_tomorrow_and_maturity(self):
        studio.tend_garden()
        initial=space.now()
        for day in range(1,7):
            with patch.object(space,'now',return_value=initial+timedelta(days=day)):studio.tend_garden()
        self.assertTrue(all(p['stage']==4 for p in studio.garden()['plants']))

    def test_game_stale_duplicate_and_finished_moves(self):
        game=studio.new_game(); result=studio.move(game['id'],0,0)
        self.assertEqual(result['board'].count('X'),1);self.assertEqual(result['board'].count('O'),1)
        with self.assertRaises(ValueError):studio.move(game['id'],0,1)
        with self.assertRaises(ValueError):studio.move(game['id'],1,0)
        with self.assertRaises(ValueError):studio.move('other',1,1)
        with self.assertRaises(ValueError):studio.move(game['id'],1,True)

    def test_bot_blocks_win_and_takes_win(self):
        self.assertEqual(studio.bot(['X','X','','','O','','','','']),2)
        self.assertEqual(studio.bot(['O','O','','X','X','','','','']),2)

    def test_bot_cannot_lose_against_any_legal_user_play(self):
        def explore(board):
            result=studio.winner(board)
            self.assertNotEqual(result,'X')
            if result:return
            for i,v in enumerate(board):
                if v:continue
                b=board.copy();b[i]='X'
                if studio.winner(b): self.assertNotEqual(studio.winner(b),'X');continue
                b[studio.bot(b)]='O';explore(b)
        explore(['']*9)

    def test_solo_actual_moves_draw_and_artifact(self):
        result=studio.self_game()
        self.assertEqual(len(result['moves']),9)
        self.assertIn('平局',result['summary'])
        self.assertTrue(space.read(result['artifact']['kind'],result['artifact']['filename'])[0])

    def test_public_urls_and_xml_no_arbitrary_hosts(self):
        self.assertTrue(studio.public_url('https://www.nasa.gov/example/'))
        for url in ('https://nasa.gov.evil.com/', 'https://www.nasa.gov@127.0.0.1/', 'file:///C:/notes.txt', 'http://localhost/', 'https://www.nasa.gov:123/'):
            self.assertFalse(studio.public_url(url),url)
        with self.assertRaises(ValueError):studio.fetch('arbitrary')

    def test_grounded_reading_source_and_original_excerpt(self):
        self.enable()
        entry={'title':'A real test','url':'https://www.nasa.gov/example/','excerpt':'Actual excerpt','source':'NASA','published':''}
        self.llm.complete.return_value='根据这段摘要，我想了解更多。'
        with patch.object(studio,'fetch',return_value=[entry]):result=studio.reading(self.cfg,self.store,self.llm)
        text=space.read('activities',result['artifact']['filename'])[0].decode()
        self.assertIn(entry['url'],text);self.assertIn(entry['excerpt'],text);self.assertIn('没有读取全文',text)
        self.assertEqual(self.store.count_messages(),0)

    def test_failed_reading_is_not_recorded_as_completed(self):
        self.enable()
        with patch.object(studio,'fetch',side_effect=ValueError('offline')):
            with self.assertRaises(ValueError):a.run(self.cfg,self.store,self.llm,'reading')
        self.assertEqual(a.actions()[0]['status'],'failed');self.assertEqual(a.get('activity_counts',{}),{})

    def test_rhythm_inertia_and_no_relationship_change(self):
        before=self.agent.stage();a.run(self.cfg,self.store,self.llm,'rest')
        current=a.rhythms();self.assertGreater(current['energy'],.68);self.assertEqual(self.agent.stage(),before)
        with patch.object(space,'now',return_value=space.now()+timedelta(hours=20)):
            self.assertAlmostEqual(a.rhythms()['energy'],.68,places=2)

    def test_scheduler_respects_voice_focus_quiet_idle_and_pause(self):
        from app import companion_hub
        from app.util_time import iso,now
        self.enable();engine=ProactiveEngine(self.cfg,self.store,self.agent)
        self.store.set_state('last_user_activity',iso(now()-timedelta(hours=1)))
        with patch.object(engine,'is_quiet_now',return_value=False):
            self.assertTrue(a.due(engine))
            self.store.set_state('hub_voice_until',iso(now()+timedelta(minutes=2)));self.assertFalse(a.due(engine))
            self.store.set_state('hub_voice_until',None)
            companion_hub.focus_start(25);self.assertFalse(a.due(engine));companion_hub.focus_finish(True)
            a.update_permissions({'paused':True});self.assertFalse(a.due(engine))

    def test_scheduler_daily_and_interval_limits(self):
        from app.util_time import iso,now
        self.enable();engine=ProactiveEngine(self.cfg,self.store,self.agent)
        self.store.set_state('last_user_activity',iso(now()-timedelta(hours=1)))
        conn=a.database();a.put('autonomous_count_'+str(space.now().date()),16,conn);conn.commit();conn.close()
        with patch.object(engine,'is_quiet_now',return_value=False):self.assertFalse(a.due(engine))

    def test_chat_pause_and_resume(self):
        self.assertIn('暂停',life.chat_action('暂停电脑操作',self.cfg,self.store,self.llm))
        self.assertFalse(a.allowed())
        self.assertIn('恢复',life.chat_action('恢复电脑操作',self.cfg,self.store,self.llm))
        self.assertTrue(a.allowed())


if __name__=='__main__':unittest.main()
