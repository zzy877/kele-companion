"""连续对话升级回归：不使用真实数据库、摄像头、麦克风或播放器。"""
import contextlib
import io
import json
import math
import subprocess
import sys
import tempfile
import threading
import unittest
import wave
from datetime import datetime, timedelta
from fractions import Fraction
from pathlib import Path
from unittest.mock import Mock, patch

from app import emotion, entertainment, vision
from app.agent import ChatAgent
from app.audio_coord import AudioLease
from app.config import Config
from app.db import Store
from app.llm import LLMError
from app.proactive import ProactiveEngine
from app.speech_stream import ContinuousSpeaker
import voice

class Companion(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)
        from app import own_space
        self.own_root = patch.object(own_space, 'ROOT', self.path/'own-space')
        self.own_root.start()
        self.addCleanup(self.own_root.stop)
        self.cfg = Config(self.path/'config.json')
        self.cfg.update({'experience':{'background_reflection':False},'emotion': {'daily_variation': False, 'weather': False, 'presence_awareness': False},
                         'memory': {'auto_extract': False}, 'proactive': {'enabled': True, 'quiet_hours': [0,0]},
                         'vision': {'enabled': True, 'keep_photos': False}}, persist=False)
        self.store = Store(self.path/'test.db', wal=False)
        self.llm = Mock(available=True)
        self.llm.stream.return_value = iter(['我在呢。'])
        self.agent = ChatAgent(self.cfg, self.store, self.llm)
    def tearDown(self):
        self.agent.close()
        self.store.close_all()
        self.tmp.cleanup()
    def test_brief_answers_are_neutral(self):
        for text in ('嗯','哦。','随便','没事','算了','无所谓'):
            self.assertEqual(emotion.detect_event(text, hour=12)[0], 'none')
    def test_own_distress_is_care_not_rejection(self):
        state,_ = emotion.update(emotion.EmotionState(), '今天很烦，压力好大', datetime.now())
        self.assertGreater(state.concern,0)
        self.assertEqual(state.unresolved,[])
        self.assertGreater(state.mood,0)
    def test_explicit_rejection_respects_space(self):
        state,_ = emotion.update(emotion.EmotionState(), '别烦我', datetime.now())
        self.assertLess(state.mood,.15)
        self.assertIn('空间',state.unresolved[0])
    def test_negative_positive_words_do_not_raise_mood(self):
        for text in ('不喜欢你','不爱你','没有好消息','没成功了'):
            self.assertNotIn(emotion.detect_event(text, hour=12)[0], ('praise','good_news'))
    def test_habituation(self):
        state=emotion.EmotionState(); stamp=datetime.now()
        state,_=emotion.update(state,'喜欢你',stamp); first=state.mood-.15
        previous=state.mood
        state,_=emotion.update(state,'喜欢你',stamp)
        self.assertLess(state.mood-previous,first)
    def test_legacy_state_and_finite_bounds(self):
        old=emotion.EmotionState.from_json('{"mood":0.4,"unresolved":["旧的心情"]}')
        self.assertEqual(old.unresolved,['旧的心情'])
        self.assertEqual(old.playfulness,.55)
        state=emotion.EmotionState.from_json('{"mood":NaN,"energy":Infinity,"concern":5,"social_need":-5}')
        self.assertTrue(math.isfinite(state.mood) and math.isfinite(state.energy))
        self.assertEqual((state.concern,state.social_need),(1,0))
    def test_journal_limits_do_not_delete_history(self):
        from app import journal
        for i in range(journal.NOTE_MAX+3):journal.add_note(self.store,f'第{i}条珍贵想法')
        for i in range(journal.SELF_MAX+3):journal.add_self_view(self.store,f'我第{i}次发现自己喜欢这样的聊天')
        journal.set_stance(self.store,'聊天','喜欢慢慢聊')
        journal.set_stance(self.store,'聊天','今天想聊快一点')
        history=journal.history(self.store)
        self.assertEqual(len(history['notes']),journal.NOTE_MAX+3)
        self.assertEqual(len(history['self_view']),journal.SELF_MAX+3)
        self.assertEqual(len(history['stances']),2)
        self.assertEqual(len(journal.load_notes(self.store)),journal.NOTE_MAX)
    def test_read_decay_does_not_write_state(self):
        state=emotion.EmotionState(mood=.8,concern=.8,updated_at=(datetime.now()-timedelta(hours=5)).isoformat())
        emotion.save(self.store,state); before=self.store.get_state('emotion_state')
        self.assertLess(self.agent.current_emotion().concern,.3)
        self.assertEqual(self.store.get_state('emotion_state'),before)
    def test_new_day_blends_old_state(self):
        self.cfg.update({'emotion':{'daily_variation':True}},persist=False)
        state=emotion.EmotionState(mood=.7,energy=.3,updated_at=datetime.now().isoformat(),unresolved=['昨晚'],note_turn=1,turn_count=2)
        emotion.save(self.store,state)
        with patch('app.agent.days_mod.day_start',return_value=(-.2,.8,Mock(label='测试'))):
            self.agent._apply_daily_reset()
        new=emotion.load(self.store)
        self.assertAlmostEqual(new.mood,.385,places=3)
        self.assertAlmostEqual(new.energy,.525,places=3)
        self.assertEqual(new.unresolved,['昨晚'])
    def test_ack_precedes_capture_and_only_one_visual_call(self):
        with patch('app.agent.vision_mod.grab',return_value=(b'jpeg',80)) as capture, \
             patch('app.agent.vision_mod.stream_reply',return_value=iter(['看到你的画面啦。'])) as stream, \
             patch('app.agent.vision_mod.PHOTO_DIR',self.path/'photos'):
            events=self.agent.chat_stream('看看我',voice_mode=True)
            for event in events:
                if event['type']=='ack': break
            capture.assert_not_called()
            rest=list(events)
            capture.assert_called_once(); stream.assert_called_once()
            self.llm.stream.assert_not_called()
            self.assertFalse((self.path/'photos').exists())
            self.assertIn('delta',[e['type'] for e in rest])
    def test_capture_failure_is_grounded(self):
        with patch('app.agent.vision_mod.grab',side_effect=vision.VisionError('模拟失败')):
            list(self.agent.chat_stream('看看我'))
        prompts=self.llm.stream.call_args.args[0]
        self.assertIn('不要描述或猜测',prompts[0]['content'])
    def test_vision_failure_preserves_user_and_returns_notice(self):
        with patch('app.agent.vision_mod.grab',return_value=(b'jpeg',80)), \
             patch('app.agent.vision_mod.stream_reply',side_effect=LLMError('模拟断线')):
            events=list(self.agent.chat_stream('看看我'))
        self.assertTrue(any(e['type']=='notice' and '模拟断线' in e.get('message','') for e in events))
        self.assertEqual(self.store.conn().execute('SELECT content FROM messages WHERE role=\'user\'').fetchone()[0],'看看我')
    def test_stream_payload_does_not_mutate_history_or_config(self):
        self.cfg.update({'llm':{'vision_api_key':'test-key','vision_base_url':'https://example.invalid/v1'}},persist=False)
        messages=[{'role':'system','content':'可乐'},{'role':'user','content':'看看我'}]
        original=json.dumps(messages); config=json.dumps(self.cfg.section('llm'))
        with patch('app.llm.LLM') as cls:
            cls.return_value.stream.return_value=iter(['好呀'])
            self.assertEqual(list(vision.stream_reply(self.cfg,messages,b'jpeg')),['好呀'])
            payload=cls.return_value.stream.call_args.args[0]
            self.assertEqual(payload[-1]['content'][1]['type'],'image_url')
        self.assertEqual(json.dumps(messages),original)
        self.assertEqual(json.dumps(self.cfg.section('llm')),config)
    def test_short_ack_plays_before_finish(self):
        buf=io.BytesIO()
        with wave.open(buf,'wb') as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(8000);w.writeframes(b'\x01\x00'*800)
        played=threading.Event()
        speaker=ContinuousSpeaker(lambda text:{'ok':True,'audio':buf.getvalue()},lambda path:(played.set() or True,''),self.path/'speech')
        speaker.start();speaker.say('好呀，我看一眼。')
        try: self.assertTrue(played.wait(1),'短首句不能等全文结束')
        finally: speaker.finish()
    def test_hands_free_multiple_turns_no_input(self):
        engine=Mock();engine.probe.return_value={'preferred_tts':'mock','preferred_stt':'cloud'}
        agent=Mock();agent.chat_stream.side_effect=lambda text,**kw:iter([{'type':'delta','text':'我在。'}])
        with patch.object(voice,'CONFIG',self.cfg),patch.object(voice,'VoiceEngine',return_value=engine), \
             patch.object(voice,'ChatAgent',return_value=agent),patch.object(voice,'DATA_DIR',self.path), \
             patch.object(voice,'listen',side_effect=['','你好','再聊一句','结束语音']) as listen, \
             patch.object(voice.time,'sleep'),patch('builtins.input',side_effect=AssertionError('禁止回车等待')), \
             patch.object(sys,'argv',['voice.py','--loop','--no-speak']),contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(voice.main(),0)
        self.assertEqual(listen.call_count,4)
        self.assertEqual([c.args[0] for c in agent.chat_stream.call_args_list],['你好','再聊一句'])
        agent.close.assert_called_once()
    def test_stop_command_is_not_normal_farewell(self):
        self.assertEqual(voice.voice_command('可乐，结束语音。'),'stop')
        self.assertEqual(voice.voice_command('我想结束语音会议后找你聊聊'),'')
        self.assertEqual(voice.voice_command('再见'),'')
    def test_negated_look_request_does_not_capture(self):
        for text in ('别看我','不用看看我','不要看我'):
            self.assertFalse(vision.is_look_request(text))
        self.assertTrue(vision.is_look_request('可乐，看看我'))
    def test_proactive_voice_does_not_interrupt_conversation(self):
        from app.server import App
        app=App.__new__(App);app.voice=Mock();app.store=self.store
        lease=Mock();lease.acquire.return_value=False
        with patch('app.audio_coord.AudioLease',return_value=lease):
            ok,message=app._speak_proactive('来聊聊呀')
        self.assertFalse(ok);self.assertTrue(message.startswith('跳过：'))
        app.voice.speak.assert_not_called();lease.close.assert_called_once()
    def test_audio_mutex_across_processes(self):
        code='from app.audio_coord import AudioLease; a=AudioLease(); print(int(a.acquire())); a.close()'
        def child():
            return subprocess.check_output([sys.executable,'-c',code],cwd=Path(__file__).parent,creationflags=subprocess.CREATE_NO_WINDOW,text=True).strip()
        lease=AudioLease()
        try:
            self.assertTrue(lease.acquire()); self.assertEqual(child(),'0')
        finally: lease.close()
        self.assertEqual(child(),'1')
    def test_puzzle_solution_uses_each_card_and_equals_24(self):
        import ast
        for cards in ([3,3,8,8],[1,2,3,4],[6,6,6,6]):
            answer=entertainment.solve24(cards)
            tree=ast.parse(answer.replace('×','*').replace('÷','/'),mode='eval')
            self.assertEqual(sorted(n.value for n in ast.walk(tree) if isinstance(n,ast.Constant)),sorted(cards))
            def calculate(n):
                if isinstance(n,ast.Constant):return Fraction(n.value)
                a,b=calculate(n.left),calculate(n.right)
                return {ast.Add:lambda:a+b,ast.Sub:lambda:a-b,ast.Mult:lambda:a*b,ast.Div:lambda:a/b}[type(n.op)]()
            self.assertEqual(calculate(tree.body),24)
        self.assertIsNone(entertainment.solve24([1,1,1,1]))
    def test_actual_artifacts_append_without_changing_memories(self):
        self.store.add_message('user','我们的旧聊天')
        self.store.upsert_memory('profile','我们的旧记忆')
        before=[tuple(r) for r in self.store.conn().execute('SELECT * FROM memories')]
        a=entertainment.run(self.store,kind='drawing',directory=self.path/'art')
        b=entertainment.run(self.store,kind='puzzle',directory=self.path/'art')
        svg=(self.path/'art'/a['artwork']).read_text(encoding='utf-8')
        self.assertEqual(svg.count('<circle'),91)
        self.assertNotEqual(a['filename'],b['filename'])
        self.assertIn('牌：',(self.path/'art'/b['filename']).read_text(encoding='utf-8'))
        self.assertEqual([tuple(r) for r in self.store.conn().execute('SELECT * FROM memories')],before)
        self.assertEqual(self.store.conn().execute('SELECT content FROM messages').fetchone()[0],'我们的旧聊天')
        self.assertIn('五局',entertainment.prompt_block(self.store))
    def test_artifact_paths_are_bounded(self):
        with patch.object(entertainment,'ACTIVITY_DIR',self.path/'art'):
            a=entertainment.run(kind='drawing')
            self.assertTrue(entertainment.read_artifact(a['artwork'])[0].startswith(b'<svg'))
            for name in ('../config.json','config.json',a['artwork']+'/../../config.json'):
                with self.assertRaises(ValueError):entertainment.read_artifact(name)
        with self.assertRaises(ValueError):entertainment.run(kind='shell',directory=self.path)
    def test_activity_idle_interval_quiet_and_off_gates(self):
        engine=ProactiveEngine(self.cfg,self.store,self.agent)
        with patch.object(engine,'idle_hours',return_value=.6),patch.object(engine,'is_quiet_now',return_value=False), \
             patch('app.entertainment.run',return_value={'title':'活动'}) as run:
            engine._maybe_entertain();run.assert_called_once();run.reset_mock()
            self.store.set_state('last_entertainment_at',datetime.now().astimezone().isoformat())
            engine._maybe_entertain();run.assert_not_called()
            self.store.set_state('last_entertainment_at','')
            self.cfg.update({'proactive':{'entertainment_enabled':False}},persist=False)
            engine._maybe_entertain();run.assert_not_called()
            self.cfg.update({'proactive':{'entertainment_enabled':True}},persist=False)
            with patch.object(engine,'idle_hours',return_value=.1):engine._maybe_entertain()
            with patch.object(engine,'is_quiet_now',return_value=True):engine._maybe_entertain()
            run.assert_not_called()

if __name__=='__main__':unittest.main()
