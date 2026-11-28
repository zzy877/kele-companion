"""完善后的行为测试。全部使用临时数据库，绝不向真实聊天写测试消息。"""
from __future__ import annotations
import contextlib
import io
import json
import shutil
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from app.agent import ChatAgent
from app.config import Config, redact, _strip_placeholders
from app.db import Store
from app import memory, persona
from app.proactive import ProactiveEngine
from app.util_text import norm_key
from app.util_time import now
import voice

ROOT = Path(__file__).resolve().parent

class FakeLLM:
    available = True
    def __init__(self, payload='[]'):
        self.payload = payload
    def complete(self, *args, **kwargs):
        return self.payload
    def stream(self, messages):
        yield '嗯，听你说。'

class Improvements(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='kele-improvements-')
        self.path = Path(self.temp.name)
        self.cfg = Config(self.path / 'config.json')
        self.cfg.update({'emotion': {'presence_awareness': False, 'weather': False,
                                     'daily_variation': False},
                         'proactive': {'quiet_hours': [0, 0]}}, persist=False)
        self.store = Store(self.path / 'test.db', wal=False)
        self.agents = []
    def tearDown(self):
        for agent in self.agents:
            agent.close()
        self.store.close_all()
        self.temp.cleanup()
    def agent(self, llm=None):
        agent = ChatAgent(self.cfg, self.store, llm or FakeLLM())
        self.agents.append(agent)
        return agent
    def test_similar_facts_do_not_overwrite(self):
        first = self.store.upsert_memory('preference', '用户喜欢香菜')
        second = self.store.upsert_memory('preference', '用户不喜欢香菜')
        self.assertNotEqual(first['id'], second['id'])
        self.assertEqual(self.store.get_memory(first['id'])['content'], '用户喜欢香菜')
    def test_similar_plans_keep_both_originals(self):
        first = self.store.upsert_memory('commitment', '我明天要去图书馆还书')
        second = self.store.upsert_memory('commitment', '我明天不去图书馆还书了')
        self.assertNotEqual(first['id'], second['id'])
        self.assertEqual(self.store.get_memory(first['id'])['content'], first['content'])
    def test_equivalent_names_still_merge(self):
        a = self.store.upsert_memory('profile', '用户叫小明')
        b = self.store.upsert_memory('profile', '用户的名字是小明。')
        self.assertEqual(a['id'], b['id'])
    def test_repeated_numbers_remain_distinct(self):
        a = self.store.upsert_memory('preference', '我一般11点睡')
        b = self.store.upsert_memory('preference', '我一般1点睡')
        self.assertNotEqual(a['id'], b['id'])
        self.assertNotEqual(norm_key('profile', '22岁'), norm_key('profile', '2岁'))
        self.assertNotEqual(norm_key('preference', '用户喜欢吉他'),
                            norm_key('preference', '用户喜欢吉'))

    def test_local_quote_and_model_rewrite_are_not_saved_twice(self):
        message = self.store.add_message('user', '我明天下午3点要去图书馆还书')
        saved = memory.remember(self.store, memory.heuristic_extract(message['content']),
                                message_id=message['id'])
        rewritten = memory.remember(self.store, [{'type': 'commitment',
                'content': '用户计划明天下午3点去图书馆还书。', 'evidence': message['content'],
                'event_status': 'planned'}], message_id=message['id'])
        self.assertEqual(saved[0]['id'], rewritten[0]['id'])
        self.assertEqual(len(self.store.list_memories()), 1)
        self.assertEqual(self.store.list_memories()[0]['content'], message['content'])
    def test_legacy_numeric_collision_is_not_reused(self):
        a = self.store.upsert_memory('preference', '我一般11点睡')
        self.store.conn().execute('UPDATE memories SET norm_key=? WHERE id=?',
                                 (norm_key('preference', '我一般1点睡'), a['id']))
        self.store.conn().commit()
        b = self.store.upsert_memory('preference', '我一般1点睡')
        self.assertNotEqual(a['id'], b['id'])
    def test_evidence_contains_original_and_message_time(self):
        message = self.store.add_message('user', '我明天要去图书馆还书',
                                        created_at='2026-10-13T23:59:00+08:00')
        items = memory.heuristic_extract(message['content'],
                datetime.fromisoformat(message['created_at']))
        saved = memory.remember(self.store, items, message_id=message['id'])
        self.assertEqual(saved[0]['evidence'], message['content'])
        self.assertEqual(saved[0]['observed_at'], message['created_at'])
        self.assertEqual(saved[0]['event_status'], 'planned')
        self.assertIn('2026-10-14', saved[0]['expires_at'])
    def test_unquoted_evidence_cannot_write_memory(self):
        msg = self.store.add_message('user', '我喜欢咖啡')
        saved = memory.remember(self.store, [{'content': '用户喜欢茶',
                      'evidence': '我喜欢茶'}], message_id=msg['id'])
        self.assertEqual(saved, [])
        self.assertEqual(self.store.list_memories(), [])
    def test_assistant_and_test_messages_are_not_fact_sources(self):
        for role, source in [('assistant', 'chat'), ('user', 'test'), ('user', 'benchmark')]:
            msg = self.store.add_message(role, '我不吃香菜', source=source)
            saved = memory.remember(self.store, memory.heuristic_extract(msg['content']),
                                    message_id=msg['id'])
            self.assertEqual(saved, [])
        self.assertEqual(self.store.list_memories(), [])
    def test_empty_model_result_does_not_fall_back_to_noise(self):
        saved = memory.remember_from_message(self.store, FakeLLM('[]'), '我喜欢测试')
        self.assertEqual(saved, [])
    def test_fabricated_model_evidence_is_rejected(self):
        model = FakeLLM(json.dumps([{'type': 'profile', 'content': '用户和女同学玩游戏',
                                    'evidence': '我和女同学玩游戏'}], ensure_ascii=False))
        self.assertEqual(memory.llm_extract(model, '我和朋友玩游戏'), [])
    def test_plan_cannot_be_extracted_as_completed(self):
        model = FakeLLM(json.dumps([{'type': 'event', 'content': '用户已经吃了火锅',
                                    'evidence': '我想约朋友去吃火锅'}], ensure_ascii=False))
        self.assertEqual(memory.llm_extract(model, '我想约朋友去吃火锅'), [])
    def test_hypothetical_message_does_not_become_fact(self):
        self.assertEqual(memory.heuristic_extract('假如我明天要去面试'), [])
        model = FakeLLM(json.dumps([{'type': 'preference', 'content': '用户不吃香菜',
                                    'evidence': '我不吃香菜'}], ensure_ascii=False))
        self.assertEqual(memory.llm_extract(model, '这是测试句子：我不吃香菜'), [])
    def test_afternoon_time_and_day_after_tomorrow(self):
        anchor = datetime(2026, 10, 13, 23, 59, tzinfo=timezone(timedelta(hours=8)))
        self.assertEqual(memory._extract_due_at('明天下午3点要去面试', anchor),
                         anchor.replace(day=14, hour=15, minute=0, second=0))
        self.assertEqual(memory._extract_due_at('大后天上午9点开会', anchor).day, 16)
        self.assertEqual(memory._extract_due_at('明天上午9点半开会', anchor).minute, 30)
    def test_recall_prompt_distinguishes_plan_from_fact(self):
        block = persona.memory_block([{'type': 'commitment', 'content': '用户明天去面试',
                'observed_at': '2026-10-13T23:59:00+08:00', 'event_status': 'planned',
                'evidence': '我明天去面试'}])
        self.assertIn('2026-10-13 23:59', block)
        self.assertIn('未确认完成', block)
        self.assertIn('他的原话', block)
    def test_no_recall_does_not_claim_first_meeting(self):
        self.assertNotIn('第一次见面', persona.memory_block([]).split('不能据此')[0])

    def test_missing_sensor_data_does_not_license_invented_observations(self):
        messages, _, _ = self.agent().build_messages('明天去还书')
        self.assertIn('不编造他那边下雨', messages[0]['content'])
        self.assertIn('以前的照片不是实时画面', messages[0]['content'])
    def test_history_has_message_timestamps(self):
        self.store.add_message('user', '明天我要面试', created_at='2026-10-12T20:00:00+08:00')
        messages, _, _ = self.agent().build_messages('后来呢')
        self.assertIn('2026-10-12 20:00', messages[0]['content'])
        self.assertEqual(messages[1]['content'], '明天我要面试')
    def test_reply_does_not_wait_for_model_memory_extraction(self):
        entered, release = threading.Event(), threading.Event()
        class Slow(FakeLLM):
            def complete(inner, *args, **kwargs):
                entered.set()
                release.wait(5)
                return json.dumps([{'type': 'preference', 'content': '用户喜欢咖啡',
                                    'evidence': '我喜欢咖啡'}], ensure_ascii=False)
        agent = self.agent(Slow())
        try:
            result = agent.chat('我喜欢咖啡')
            self.assertEqual(result['text'], '嗯，听你说。')
            self.assertTrue(entered.wait(1))
            self.assertFalse(release.is_set())
        finally:
            release.set()
            agent.close()
        self.assertEqual(self.store.list_memories()[0]['evidence'], '我喜欢咖啡')
    def test_disabling_memory_disables_both_paths(self):
        self.cfg.update({'memory': {'auto_extract': False}}, persist=False)
        agent = self.agent()
        agent.chat('我不吃香菜')
        agent.close()
        self.assertEqual(self.store.list_memories(), [])
    def test_her_mood_is_not_recorded_as_his_mood(self):
        self.agent().tick_emotion('嗯')
        self.assertIsNone(self.store.get_state('last_user_mood'))
    def test_explicit_user_sadness_is_recorded(self):
        self.agent().tick_emotion('我今天很难过')
        self.assertLess(self.store.get_state('last_user_mood'), 0)
    def test_old_topics_are_not_automatically_followed_up(self):
        self.store.add_message('user', '我最近在做一个项目',
                               created_at=(now() - timedelta(days=7)).isoformat())
        engine = ProactiveEngine(self.cfg, self.store, self.agent())
        self.assertEqual(engine._followup_material(), '')
    def test_completed_topics_are_not_asked_as_pending(self):
        self.store.add_message('user', '我的项目已经完成了')
        engine = ProactiveEngine(self.cfg, self.store, self.agent())
        self.assertEqual(engine._followup_material(), '')
    def test_proactive_context_includes_her_notes(self):
        self.store.set_state('her_self_view', ['我总会先问他吃饭没有'])
        seen = []
        class Capture(FakeLLM):
            def complete(inner, messages, **kwargs):
                seen.extend(messages)
                return '今天怎么样呀？'
        self.agent(Capture()).proactive_message('evening', '一天结束')
        self.assertIn('我总会先问他吃饭没有', seen[0]['content'])
    def test_repeated_proactive_messages_are_skipped(self):
        engine = ProactiveEngine(self.cfg, self.store, self.agent(FakeLLM('嗯，听你说。')))
        self.store.log_proactive('morning', '嗯，听你说。', None)
        with patch.object(engine, 'evaluate_and_consume', return_value=[
                {'reason': 'reengage', 'detail': '闲聊'}]):
            result = engine.tick()
        self.assertFalse(result['sent'])
    def test_all_audio_api_keys_are_redacted_and_placeholders_ignored(self):
        config = {'voice': {'stt_api_key': 'secret-a', 'tts_api_key': 'secret-b'},
                  'llm': {'vision_api_key': 'secret-c'}}
        self.assertNotIn('secret-', json.dumps(redact(config)))
        incoming = {'voice': {'stt_api_key': '********', 'tts_api_key': '********'}}
        self.assertEqual(_strip_placeholders(incoming), {'voice': {}})
    def test_smart_recording_limit_and_explicit_override(self):
        self.assertEqual(voice.recording_limit(None, 'auto', 30), 300)
        self.assertEqual(voice.recording_limit(None, 'manual', 6), 300)
        self.assertEqual(voice.recording_limit(10, 'auto', 30), 10)
        self.assertEqual(voice.recording_limit(None, 'fixed', 6), 6)
    def test_launcher_has_no_hidden_six_second_limit(self):
        source = (ROOT / '语音对话.cmd').read_text(encoding='utf-8')
        self.assertNotIn('--seconds 6', source)
    def test_banner_still_prints_its_title(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            voice.banner('第 1 轮')
        self.assertIn('第 1 轮', out.getvalue())
    def test_startup_never_clears_history_or_uses_shutdown_to_probe(self):
        source = (ROOT / '启动-可乐.ps1').read_text(encoding='utf-8-sig')
        self.assertNotIn('DELETE FROM messages', source)
        self.assertNotIn('/api/shutdown', source)

    def test_upgrade_preserves_all_existing_rows(self):
        self.store.add_message('user', '我们之前聊过的事')
        self.store.upsert_memory('preference', '用户不吃香菜', pinned=True)
        self.store.set_state('her_notes', '[{"text":"一直记得他的话"}]')
        tables = ('conversations', 'messages', 'memories', 'reminders', 'kv', 'proactive_log')
        before = {t: [tuple(r) for r in self.store.conn().execute(f'SELECT * FROM {t} ORDER BY 1')]
                  for t in tables}
        self.store.conn().execute('DROP TABLE memory_evidence')
        self.store.conn().commit()
        self.store.close_all()
        self.store = Store(self.path / 'test.db', wal=False)
        after = {t: [tuple(r) for r in self.store.conn().execute(f'SELECT * FROM {t} ORDER BY 1')]
                 for t in tables}
        self.assertEqual(before, after)

    def test_manual_recording_can_end_before_device_returns_samples(self):
        from app import recorder
        captured = []
        def fake_run(script, **kwargs):
            captured.append(script)
            return 0, 'OK|16000|1|16|32000|rms=100|speech=500', ''
        with patch.object(recorder, '_run', fake_run):
            ok, _ = recorder.record(self.path / "it's.wav", seconds=300, clear_stop_flag=False)
        self.assertTrue(ok)
        self.assertIn("it''s.wav", captured[0])
        source = recorder.CSHARP
        loop = source[source.index('while (waited'):]
        self.assertLess(loop.index('File.Exists(stopFlag)'), loop.index('if (recorded <= 0) continue'))

    def test_performance_diagnosis_does_not_touch_live_data(self):
        from app.server import isolated_agent
        from types import SimpleNamespace
        self.store.add_message('user', '我们的真实聊天')
        self.store.upsert_memory('preference', '用户不吃香菜')
        self.store.set_state('her_notes', '[{"text":"记得我们的事"}]')
        tables = ('messages', 'memories', 'kv', 'proactive_log')
        before = {t: [tuple(r) for r in self.store.conn().execute(f'SELECT * FROM {t} ORDER BY 1')]
                  for t in tables}
        app = SimpleNamespace(config=self.cfg, store=self.store, llm=FakeLLM())
        with isolated_agent(app) as agent:
            result = agent.chat('我明天要去面试')
            self.assertTrue(result['text'])
            self.assertNotEqual(agent.store.path, self.store.path)
        after = {t: [tuple(r) for r in self.store.conn().execute(f'SELECT * FROM {t} ORDER BY 1')]
                 for t in tables}
        self.assertEqual(before, after)

    def test_auto_recording_also_accepts_enter(self):
        from app import recorder
        keys = ['\r']
        started, stopped = threading.Event(), threading.Event()
        def fake_record(path, seconds, mic, **kwargs):
            started.set()
            stopped.wait(2)
            path.write_bytes(b'test-audio')
            return True, 'rms=500，speech=1000'
        class Engine:
            def probe(self): return {'preferred_stt': 'cloud'}
            def transcribe(self, *args, **kwargs): return {'ok': True, 'text': '长句说完了'}
        import msvcrt
        with patch.object(voice, 'DATA_DIR', self.path / 'data'), \
             patch.object(voice.CONFIG, 'get', side_effect=lambda sec, key, default=None: default), \
             patch.object(recorder, 'record', fake_record), \
             patch.object(recorder, 'clear_stop'), \
             patch.object(recorder, 'request_stop', side_effect=stopped.set), \
             patch.object(msvcrt, 'kbhit', side_effect=lambda: started.is_set() and bool(keys)), \
             patch.object(msvcrt, 'getwch', side_effect=lambda: keys.pop()):
            (self.path / 'data').mkdir()
            with contextlib.redirect_stdout(io.StringIO()):
                text = voice.listen(300, Engine())
        self.assertTrue(stopped.is_set())
        self.assertEqual(text, '长句说完了')

    @staticmethod
    def sse(delta):
        return ('data: ' + json.dumps({'choices': [{'delta': delta}]}) + '\n').encode()

    def test_stream_yields_first_piece_before_consuming_rest(self):
        from app.llm import LLM
        self.cfg.update({'llm': {'api_key': 'test'}}, persist=False)
        consumed = []
        class Response:
            closed = False
            def __iter__(inner):
                consumed.append('first')
                yield self.sse({'content': '第一句。'})
                consumed.append('second')
                yield self.sse({'content': '第二句。'})
                yield b'data: [DONE]\n'
            def close(inner): inner.closed = True
        response = Response()
        llm = LLM(self.cfg)
        with patch.object(llm, '_request', return_value=response):
            stream = llm.stream([{'role': 'user', 'content': '你好'}])
            self.assertEqual(next(stream), '第一句。')
            self.assertEqual(consumed, ['first'])
            stream.close()
        self.assertTrue(response.closed)

    def test_reasoning_only_stream_still_retries(self):
        from app.llm import LLM
        self.cfg.update({'llm': {'api_key': 'test'}}, persist=False)
        class Response:
            def __init__(inner, frames): inner.frames = frames
            def __iter__(inner): return iter(inner.frames)
            def close(inner): pass
        first = Response([self.sse({'reasoning_content': '只思考没有正文'})])
        second = Response([self.sse({'content': '在的。'})])
        llm = LLM(self.cfg)
        with patch.object(llm, '_request', side_effect=[first, second]) as request:
            self.assertEqual(''.join(llm.stream([])), '在的。')
            self.assertEqual(request.call_count, 2)
            self.assertGreater(request.call_args_list[1].args[1]['max_tokens'],
                               request.call_args_list[0].args[1]['max_tokens'])

    def test_stream_disconnect_preserves_partial_reply(self):
        from app.llm import LLM
        self.cfg.update({'llm': {'api_key': 'test'}, 'memory': {'auto_extract': False}}, persist=False)
        class Response:
            def __iter__(inner):
                yield self.sse({'content': '这句话先说出来。'})
                raise OSError('connection reset')
            def close(inner): pass
        llm = LLM(self.cfg)
        with patch.object(llm, '_request', return_value=Response()):
            result = self.agent(llm).chat('你好')
        self.assertEqual(result['text'], '这句话先说出来。')
        self.assertEqual(result['message']['content'], '这句话先说出来。')

    def test_emotion_speed_does_not_touch_config_or_other_threads(self):
        from app.voice import VoiceEngine
        from app.speech_stream import _speed_context
        self.cfg.update({'voice': {'tts_speed': 1.0}})
        original = self.cfg.path.read_bytes()
        engine = VoiceEngine(self.cfg)
        other = []
        with _speed_context(engine.synthesize, 1.1):
            self.assertAlmostEqual(engine._cfg('tts_speed'), 1.1)
            thread = threading.Thread(target=lambda: other.append(engine._cfg('tts_speed')))
            thread.start()
            thread.join()
            self.assertEqual(other, [1.0])
        self.assertEqual(engine._cfg('tts_speed'), 1.0)
        self.assertEqual(self.cfg.path.read_bytes(), original)

    def test_emotion_decay_handles_mixed_timezone_history(self):
        from app.emotion import EmotionState, apply_decay
        state = EmotionState(mood=-0.4, updated_at='2026-10-13T09:00:00+08:00')
        changed = apply_decay(state, datetime(2026, 10, 13, 12, 0))
        self.assertGreater(changed.mood, -0.4)

if __name__ == '__main__':
    unittest.main(verbosity=2)
