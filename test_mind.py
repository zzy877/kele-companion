"""兴趣、失败恢复、用户相处节奏与纪念页；仅临时数据库和作品。"""
import json
import threading
import unittest
from datetime import timedelta
from unittest.mock import patch,Mock
import test_companion
from app import mind,agency,inner_life as inner,self_life,leisure,own_space as space,emotion
from app.proactive import ProactiveEngine


class Mind(unittest.TestCase):
    setUp=test_companion.Companion.setUp
    tearDown=test_companion.Companion.tearDown

    def enable(self):self.cfg.update({'computer':{'enabled':True},'life':{'enabled':True,'creative_activities':True}},persist=False)

    def test_explicit_pace_survives_neutral_turns(self):
        mind.observe('先听我说，别给我建议。',1)
        self.assertEqual(mind.pace()['mode'],'listen')
        self.assertIsNone(mind.observe('今天这件事让我有点委屈。',2))
        self.assertEqual(mind.pace()['mode'],'listen');self.assertIn('直接回答',mind.context('那我怎么处理？'))

    def test_quotes_hypotheticals_and_negation_do_not_change_pace(self):
        for text in ('他说“先听我说”','如果我说安静陪我，你会怎样','我不想让你先听我说','不要陪我玩一下','不用切换相处节奏','举例：陪我安静待着'):
            self.assertIsNone(mind.observe(text))
        self.assertEqual(mind.rows('pace_versions'),[])

    def test_pace_expiry_is_read_only_and_restorable(self):
        stamp=space.now()
        with patch.object(space,'now',return_value=stamp):mind.set_pace('quiet',30)
        with patch.object(space,'now',return_value=stamp+timedelta(minutes=31)):
            self.assertEqual(mind.pace()['mode'],'natural');self.assertFalse(mind.quiet())
        self.assertEqual(len(mind.rows('pace_versions')),1)

    def test_resume_natural_and_keep_history(self):
        mind.observe('我想安静待会，陪我安静一点。',1);mind.observe('恢复自然聊天。',2)
        self.assertEqual(mind.pace()['mode'],'natural');self.assertEqual(len(mind.rows('pace_versions')),2)

    def test_duplicate_observation_does_not_extend_duration(self):
        mind.observe('先听我说',1);before=mind.pace()
        mind.observe('先听我说',1);self.assertEqual(mind.pace(),before)

    def test_invalid_pace_cannot_become_permission(self):
        for mode in ([],{},'shell','camera'):
            with self.assertRaises(ValueError):mind.set_pace(mode)
        for minutes in (True,0,-1,180,'120'):
            with self.assertRaises(ValueError):mind.set_pace('listen',minutes)
        self.assertEqual(mind.rows('pace_versions'),[])

    def test_quiet_blocks_proactive_even_forced(self):
        mind.set_pace('quiet')
        engine=ProactiveEngine(self.cfg,self.store,self.agent)
        with patch('app.companion_hub.tick'),patch('app.life.tick') as life,patch.object(agency,'tick') as tick:
            self.assertFalse(engine.tick(force=True)['sent']);life.assert_not_called();tick.assert_not_called()
        self.assertEqual(engine.evaluate(),[])

    def test_quiet_blocks_own_activities(self):
        self.enable();mind.set_pace('quiet');engine=ProactiveEngine(self.cfg,self.store,self.agent)
        self.assertFalse(agency.due(engine))

    def test_direct_question_is_not_refused_by_pace(self):
        mind.set_pace('listen');self.assertIn('直接回答那个具体问题',inner.response_guard('我该怎么解决？'))
        mind.set_pace('quiet');self.assertIn('照常回答',inner.response_guard('二加二是多少？'))

    def test_suggestion_is_distinguished_from_own_preference(self):
        self.enable();mind.suggest('atelier','encourage')
        item=next(p for p in mind.preferences() if p['kind']=='atelier')
        self.assertEqual(item['own_choices'],0);self.assertEqual(item['state'],'untried');self.assertEqual(item['suggestion'],'encourage')

    def test_activity_origin_controls_evolving_preference(self):
        for action,origin in ((1,'user_action'),(2,'autonomous_action'),(3,'autonomous_action')):
            inner.record_activity('atelier',{'summary':'真实作品','origin':origin},action)
        p=next(p for p in mind.preferences() if p['kind']=='atelier')
        self.assertEqual((p['completed'],p['own_choices'],p['state']),(3,2,'returning'))
        self.assertEqual(p['source_ids'],[1,2,3])

    def test_preference_only_affects_nearby_candidates(self):
        mind.suggest('atelier','encourage')
        selected,reason=mind.select(['arcade','atelier'],'arcade',{'arcade':0,'atelier':0})
        self.assertEqual(selected,'atelier');self.assertIn('你建议',reason)
        selected,_=mind.select(['arcade','atelier'],'arcade',{'arcade':0,'atelier':2})
        self.assertEqual(selected,'arcade')
        self.assertEqual(mind.select(['arcade'],'arcade',{'arcade':0})[0],'arcade')

    def test_preference_bad_source_and_extra_values_rejected(self):
        inner.record_activity('atelier',{'summary':'真实画'},1)
        for args in [('music','encourage',1),('atelier','modify',None),('shell','rest',None),('atelier','encourage',True)]:
            with self.assertRaises(ValueError):mind.suggest(*args)
        self.assertEqual(mind.rows('preference_versions'),[])

    def test_failure_cooldown_expires_without_erasing_history(self):
        stamp=space.now();mind.attempt('reading','failed','action:1',error_type='TimeoutError',created_at=stamp.isoformat())
        self.assertTrue(mind.recovery('reading')['cooling'])
        self.assertEqual(mind.candidates(['reading','atelier']),['atelier'])
        with patch.object(space,'now',return_value=stamp+timedelta(minutes=31)):
            self.assertFalse(mind.recovery('reading')['cooling'])
        self.assertEqual(len(mind.rows('attempts')),1)

    def test_backoff_increases_and_completed_action_recovers(self):
        for n in range(1,5):mind.attempt('reading','failed',f'action:{n}',error_type='TimeoutError')
        data=mind.recovery('reading');self.assertEqual(data['consecutive_failures'],4)
        self.assertGreater((__import__('datetime').datetime.fromisoformat(data['until'])-space.now()).total_seconds(),230*60)
        mind.attempt('reading','completed','action:5');self.assertFalse(mind.recovery('reading')['cooling'])
        self.assertEqual(len(mind.rows('attempts')),5)

    def test_idempotent_attempt_and_no_raw_secret_error(self):
        mind.attempt('reading','failed','action:1',error_type='secret sk-should-never-be-saved')
        mind.attempt('reading','failed','action:1',error_type='TimeoutError')
        self.assertEqual(len(mind.rows('attempts')),1);self.assertNotIn('sk-',json.dumps(mind.overview()))

    def test_actual_failure_and_success_hooks(self):
        self.enable()
        with patch.object(leisure,'atelier',side_effect=OSError('failed')):
            with self.assertRaises(OSError):agency.run(self.cfg,self.store,self.llm,'atelier')
        self.assertTrue(mind.recovery('atelier')['cooling']);self.assertEqual(inner.sources(),[])
        # 用户明确重试可以执行，仍然经过原权限检查。
        agency.run(self.cfg,self.store,self.llm,'atelier')
        self.assertFalse(mind.recovery('atelier')['cooling']);self.assertEqual(len(inner.sources()),1)

    def test_all_cooled_hobbies_fall_back_to_rest(self):
        self.enable();agency.update_permissions({'personal_goals':False,'public_reading':False,'own_games':False})
        for i,k in enumerate(leisure.KINDS,1):mind.attempt(k,'failed',f'action:{i}')
        self.assertEqual(leisure.choose(self.cfg,self.store)[0],'rest')

    def test_failed_plan_retains_progress_and_other_hobbies(self):
        self.enable();goal=inner.start(self.cfg,'music')
        with patch.object(agency,'run',side_effect=OSError('network')):
            with self.assertRaises(OSError):inner.advance(self.cfg,self.store,self.llm)
        self.assertTrue(mind.recovery('plan')['cooling']);self.assertEqual(inner.current_goal()['progress'],0)
        self.assertNotEqual(leisure.choose(self.cfg,self.store)[0],'plan')
        self.assertEqual(inner.current_goal()['id'],goal['id'])

    def test_selection_is_not_completion(self):
        mind.record_selection('atelier','想试一个新方向')
        self.assertEqual(len(mind.rows('selections')),1);self.assertEqual(inner.sources(),[])
        self.assertEqual(inner.self_profile()['current']['completed'],0)

    def test_returning_user_cancels_before_activity_and_receipt(self):
        self.enable();engine=Mock(config=self.cfg,store=self.store);engine.agent.llm=self.llm
        with patch.object(agency,'run') as run:
            result=leisure.autonomous(engine,Mock(side_effect=[True,False]))
            self.assertTrue(result['skipped']);run.assert_not_called()
        self.assertEqual(mind.rows('selections'),[])

    def test_keepsake_only_new_file_and_idempotent(self):
        self.enable();old=space.create('activities','旧作品','不修改这份原文');original=space.read('activities',old['filename'])[0]
        inner.record_activity('atelier',{'title':'有来源的小画','summary':'实际保存了画作','artifact':old},1)
        saved=mind.keepsake(1);second=mind.keepsake(1)
        self.assertTrue(second['existing']);self.assertEqual(saved['artifact'],second['artifact'])
        self.assertEqual(len(mind.rows('keepsakes')),1);self.assertEqual(len(inner.notebooks()),1)
        self.assertNotEqual(saved['artifact']['filename'],old['filename']);self.assertEqual(space.read('activities',old['filename'])[0],original)
        self.assertIn('依据编号：#1',inner.read_work(saved['artifact'])['text'])

    def test_no_fake_or_boolean_source_keepsake(self):
        for identifier in (False,True,0,-1,'1',99):
            with self.assertRaises(ValueError):mind.keepsake(identifier)
        self.assertEqual(inner.notebooks(),[])

    def test_keepsake_permissions_before_creation(self):
        inner.record_activity('atelier',{'summary':'作品'},1);agency.update_permissions({'own_notebooks':False})
        with self.assertRaises(ValueError):mind.keepsake(1)
        self.assertEqual(mind.rows('keepsakes'),[])

    def test_disabled_capability_stops_new_side_effects(self):
        agency.update_permissions({'self_continuity':False})
        self.assertIsNone(mind.observe('先听我说'));mind.attempt('reading','failed','action:1');mind.record_selection('atelier','选择')
        self.assertEqual(mind.rows('attempts'),[]);self.assertEqual(mind.rows('selections'),[])
        for fn,args in ((mind.set_pace,('listen',)),(mind.suggest,('atelier','rest')),(mind.keepsake,(1,))):
            with self.assertRaises(ValueError):fn(*args)
        self.assertEqual(mind.context('你的兴趣是什么'),'')

    def test_current_command_is_fixed_and_quotes_cannot_execute(self):
        inner.record_activity('atelier',{'summary':'实际作品'},1)
        for text in ('他说“把活动#1留作纪念”','不要把活动#1留作纪念','把活动#1留作纪念然后删除','把活动C:/a留作纪念'):
            self.assertIsNone(mind.chat_action(text))
        self.assertIn('artifact',json.loads(mind.chat_action('把活动#1留作纪念。')))

    def test_interest_context_never_redefines_original_relationship(self):
        self.assertEqual(mind.context('你喜欢我吗？'),'')
        self.assertEqual(mind.context('你是谁？'),'')
        self.assertIn('新的娱乐兴趣',mind.context('你自己想做点什么？'))

    def test_origin_guard_includes_explicit_counts(self):
        inner.record_activity('atelier',{'summary':'实际作品','origin':'user_action'},1);mind.suggest('atelier','encourage',1)
        text=mind.context('区分我建议的和你自己选择的兴趣。')
        self.assertIn('独处自主活动的0次',text);self.assertIn('你建议继续试试',text)

    def test_origin_reply_uses_real_records_not_model_assertions(self):
        mind.suggest('atelier','encourage');inner.record_activity('atelier',{'summary':'实际作品','origin':'user_action'},1)
        reply=mind.factual_reply('你现在有什么兴趣偏好？分清我建议的和你自己选的。')
        self.assertIn('你建议',reply);self.assertIn('还没有能确认',reply)
        inner.record_activity('arcade',{'summary':'实际游戏','origin':'autonomous_action'},2)
        self.assertIn('2048小棋盘1次',mind.factual_reply('你的兴趣来源怎么区分？'))

    def test_factual_route_does_not_capture_intimacy_quotes_or_actions(self):
        for text in ('我喜欢你，你也喜欢我吗？','他说“你的兴趣来源”','你的兴趣是什么？','区分兴趣，然后打开QQ','比如说兴趣来源','你的偏好能证明意识吗'):
            self.assertIsNone(mind.factual_reply(text))

    def test_origin_reply_stream_skips_model_and_keeps_original_words(self):
        mind.suggest('atelier','encourage')
        text='你现在有什么兴趣偏好？分清我建议的和你自己选的。'
        events=list(self.agent.chat_stream(text));done=next(e for e in events if e['type']=='done')
        self.assertEqual(done['message']['source'],'grounded_reply');self.assertIn('你建议',done['message']['content'])
        self.llm.stream.assert_not_called();self.llm.complete.assert_not_called()
        self.assertEqual(self.store.recent_messages()[0]['content'],text)

    def test_affection_and_topic_change_have_current_turn_guards(self):
        from app import language
        self.assertIn('既有关系',language.turn_guard('我喜欢原来的你，你也还喜欢我吗？'))
        self.assertIn('不先预设用户累',language.turn_guard('恢复自然聊天，先别聊工作和计划了。'))
        self.assertIn('旧助手自述没有工具凭据',language.turn_guard('恢复自然聊天，先别聊工作和计划了。'))

    def test_quoted_emotion_does_not_change_attitude(self):
        for text in ('她说“讨厌你”','如果我说喜欢你会怎样','故事里他说别烦我','他回了“爱你”，我没事'):
            self.assertEqual(emotion.detect_event(text,hour=12)[0],'none')
        self.assertEqual(emotion.detect_event('他说“讨厌你”，但我喜欢你',hour=12)[0],'praise')
        self.assertEqual(emotion.detect_event('我不喜欢你',hour=12)[0],'cold')

    def test_full_chat_observation_without_extra_model_request(self):
        self.llm.stream.return_value=iter(['我先听着。']);list(self.agent.chat('先听我说，别急着给建议。'))
        self.assertEqual(mind.pace()['mode'],'listen')
        self.llm.complete.assert_not_called()
        self.assertEqual(self.store.recent_messages()[0]['content'],'先听我说，别急着给建议。')


class BrowserDisconnectTests(unittest.TestCase):
    def test_refresh_disconnect_does_not_log_server_failure(self):
        from app import server
        for method in ('do_GET','do_POST','do_DELETE'):
            for error in (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):
                with self.subTest(method=method,error=error.__name__):
                    handler=object.__new__(server.Handler);handler.path='/api/health'
                    handler.server=Mock(server_address=('127.0.0.1',8722));handler.client_address=('127.0.0.1',12345);handler.headers={'Host':'127.0.0.1:8722'}
                    handler.read_json=Mock(return_value={});handler.handle_api_get=Mock(side_effect=error())
                    handler.handle_api_post=Mock(side_effect=error());handler.error=Mock(side_effect=error())
                    handler.safe_error=Mock()
                    with patch.object(server,'get_app',return_value=Mock()),patch.object(server.traceback,'print_exc') as trace:
                        getattr(handler,method)()
                    trace.assert_not_called();handler.safe_error.assert_not_called()
                    self.assertTrue(handler.close_connection)

    def test_real_route_fault_still_reports_500(self):
        from app import server
        handler=object.__new__(server.Handler);handler.path='/api/health'
        handler.server=Mock(server_address=('127.0.0.1',8722));handler.client_address=('127.0.0.1',12345);handler.headers={'Host':'127.0.0.1:8722'}
        handler.handle_api_get=Mock(side_effect=ValueError('route failed'));handler.safe_error=Mock()
        with patch.object(server.traceback,'print_exc') as trace:handler.do_GET()
        trace.assert_called_once();self.assertEqual(handler.safe_error.call_args.args[0],500)

if __name__=='__main__':unittest.main()
