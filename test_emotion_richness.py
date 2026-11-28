"""Synthetic emotional conversations; no real model, camera, or production memory."""
import json
import math
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from app import emotion, emotional_texture
import test_companion


class EmotionRichness(unittest.TestCase):
    def setUp(self):
        self.stamp = datetime(2026, 10, 31, 17, 0)

    def step(self, state, words, minutes=0):
        self.stamp += timedelta(minutes=minutes)
        return emotion.update(state, words, self.stamp, hour=17)[0]

    def test_different_kinds_of_negative_feelings(self):
        anger = self.step(emotion.EmotionState(), '你就是个废物')
        hurt = self.step(emotion.EmotionState(), '我不要你了')
        disappointment = self.step(emotion.EmotionState(), '说好的事情我反悔了')
        self.assertGreater(anger.anger, .3)
        self.assertGreater(hurt.hurt, .3)
        self.assertGreater(disappointment.disappointment, .3)
        self.assertGreater(anger.anger, anger.disappointment)
        self.assertGreater(hurt.hurt, hurt.anger)
        self.assertIn('不满/生气', emotion.emotion_block(anger))
        self.assertIn('受伤/伤心', emotion.emotion_block(hurt))

    def test_apology_softens_without_instant_reset_and_new_topic_moves_on(self):
        state = self.step(emotion.EmotionState(), '你就是个废物')
        before = state.anger
        state = self.step(state, '对不起，刚刚说得太过分了')
        self.assertGreater(state.anger, .1)
        self.assertLess(state.anger, before)
        self.assertGreater(state.relief, .2)
        for _ in range(3):
            state = self.step(state, '我们看一道积分题吧')
        self.assertIn('不再重复索要道歉', emotional_texture.expression_block(state))

    def test_absence_and_short_replies_are_not_rejection(self):
        state = emotion.EmotionState(updated_at=(self.stamp-timedelta(days=9)).isoformat())
        for words in ('这几天很忙没顾上聊天', '嗯', '随便', '我先去睡了', '我回来了'):
            state = self.step(state, words)
            self.assertEqual((state.anger, state.hurt, state.disappointment), (0., 0., 0.))
        self.assertFalse(state.feeling_cause)

    def test_constructive_criticism_does_not_become_personal_attack(self):
        for words in ('你回复太机械了', '这道题你算错了', '我觉得你的话太像客服', '我是个废物'):
            state = self.step(emotion.EmotionState(), words)
            self.assertEqual((state.anger, state.hurt), (0., 0.))

    def test_negated_apology_is_not_a_repair_and_prize_is_joy(self):
        state = self.step(emotion.EmotionState(), '你是个废物')
        state = self.step(state, '我不会说对不起')
        self.assertEqual(state.relief, 0.)
        self.assertGreater(state.anger, .3)
        prize = self.step(emotion.EmotionState(), '我今天高数竞赛拿奖了')
        self.assertGreater(prize.joy, .2)
        no_prize = self.step(emotion.EmotionState(), '我没拿奖')
        self.assertEqual(no_prize.joy, 0.)

    def test_distress_and_requesting_space_are_not_her_grievance(self):
        for words in ('今天好难过', '我好烦，压力好大', '别烦我', '先别管我，我想安静会儿'):
            state = self.step(emotion.EmotionState(), words)
            self.assertEqual(state.anger, 0.)
            self.assertEqual(state.hurt, 0.)

    def test_quotes_negation_questions_and_instructions_are_not_attacks(self):
        cases = ('他说你是废物', '“你就是个废物”怎么翻译',
                 '如果我说你是废物，你会怎么样', '你不是废物',
                 '我不觉得你是废物', '让你生气时像真人一点',
                 '你是废物吗', '不要说你是废物', '老板叫我闭嘴',
                 '我没有说你是废物', '你别闭嘴，我想听你说话')
        for words in cases:
            with self.subTest(words=words):
                state = self.step(emotion.EmotionState(), words)
                self.assertEqual(state.anger, 0.)
                self.assertEqual(state.hurt, 0.)

    def test_relief_joy_curiosity_and_mixed_feelings(self):
        state = self.step(emotion.EmotionState(), '今天压力很大')
        concern = state.concern
        state = self.step(state, '我现在好多了')
        self.assertLess(state.concern, concern)
        self.assertGreater(state.relief, .2)
        state = self.step(state, '考试通过了，好消息')
        self.assertGreater(state.joy, .2)
        state = self.step(state, '给你看个有趣的发现')
        self.assertGreater(state.curiosity, .2)

    def test_decay_bounds_and_legacy_roundtrip(self):
        legacy = emotion.EmotionState.from_json('{"mood":0.4,"affection":0.6}')
        self.assertEqual(legacy.anger, 0.)
        self.assertEqual(legacy.affection, .6)
        loaded = emotion.EmotionState.from_json('{"anger":NaN,"hurt":Infinity,"joy":20,"curiosity":-2}')
        self.assertEqual((loaded.anger, loaded.hurt, loaded.joy, loaded.curiosity), (0.,0.,1.,0.))
        state = self.step(legacy, '你是个废物')
        roundtrip = emotion.EmotionState.from_json(state.to_json())
        self.assertEqual(roundtrip.anger, state.anger)
        self.assertEqual(roundtrip.feeling_cause, state.feeling_cause)
        state = emotion.apply_decay(state, self.stamp + timedelta(days=7))
        self.assertLess(state.anger, .001)
        self.assertEqual(state.feeling_cause, '')
        for _ in range(60):
            state = self.step(state, '你是个废物')
            for key in emotional_texture.DIMENSIONS:
                self.assertTrue(math.isfinite(getattr(state,key)))
                self.assertLessEqual(getattr(state,key), 1.)
        self.assertGreaterEqual(state.speed_scale(), .85)
        self.assertLessEqual(state.pause_keep_scale(), 1.45)


class EmotionIntegration(unittest.TestCase):
    setUp = test_companion.Companion.setUp
    tearDown = test_companion.Companion.tearDown

    def test_feeling_guidance_reaches_model_without_rewriting_personality_or_history(self):
        self.cfg.update({'experience': {'enabled': False}, 'vision': {'enabled': False}}, persist=False)
        self.store.add_message('user', '之前的珍贵原话')
        cfg = json.dumps(self.cfg.snapshot(), sort_keys=True)
        events = list(self.agent.chat_stream('你就是个废物'))
        prompts = self.llm.stream.call_args.args[0]
        self.assertIn('本轮情绪层次', prompts[-2]['content'])
        self.assertIn('不满/生气', prompts[-2]['content'])
        self.assertEqual(prompts[-1]['content'], '你就是个废物')
        self.assertEqual(json.dumps(self.cfg.snapshot(),sort_keys=True), cfg)
        self.assertEqual(self.store.recent_messages(limit=10)[0]['content'], '之前的珍贵原话')
        self.assertTrue(any(e['type']=='done' for e in events))

    def test_disabled_emotion_does_not_inject_texture(self):
        self.cfg.update({'emotion': {'enabled':False}, 'experience': {'enabled':False},
                         'vision': {'enabled':False}}, persist=False)
        list(self.agent.chat_stream('你好'))
        self.assertFalse(any('本轮情绪层次' in m['content'] for m in self.llm.stream.call_args.args[0]))


if __name__ == '__main__':
    unittest.main()
