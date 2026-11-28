"""Retrieval and quoted intent regression checks; no production data or devices."""
import copy
import unittest
from unittest.mock import Mock
from app import memory, language


class ContextRelevance(unittest.TestCase):
    def setUp(self):
        self.rows = [
            dict(id=1, type='preference', content='用户喜欢喝咖啡', importance=.8),
            dict(id=2, type='preference', content='用户喜欢听音乐', importance=.8),
            dict(id=3, type='profile', content='用户的专业是计算机', importance=.9),
        ]
        self.store = Mock()
        self.store.candidates_for_recall.side_effect = lambda: copy.deepcopy(self.rows)

    def test_preference_scaffolding_is_not_a_topic(self):
        found = memory.recall(self.store, '我喜欢听音乐')
        self.assertEqual([m['id'] for m in found], [2])

    def test_unrelated_pronouns_do_not_recall_profile(self):
        self.assertEqual(memory.recall(self.store, '我的心情还不错'), [])

    def test_specific_fact_remains_retrievable(self):
        self.assertEqual(memory.recall(self.store, '我的专业是什么')[0]['id'], 3)

    def test_explicit_broad_recall_still_works(self):
        found = memory.recall(self.store, '你还记得我喜欢什么吗？')
        self.assertEqual({m['id'] for m in found}, {1, 2})

    def test_pinned_fact_keeps_existing_behavior(self):
        self.rows[0]['pinned'] = True
        self.assertEqual(memory.recall(self.store, '早上好')[0]['id'], 1)

    def test_duplicate_context_does_not_erase_records(self):
        self.rows.append(dict(self.rows[1], id=4, content='我喜欢听音乐。'))
        original = copy.deepcopy(self.rows)
        found = memory.recall(self.store, '听音乐')
        self.assertEqual(len(found), 1)
        self.assertEqual(self.rows, original)
        self.store.assert_not_called()

    def test_negations_and_numbers_are_not_collapsed(self):
        self.rows = [dict(id=i, type='fact', content=s, importance=.8) for i, s in enumerate(
            ['用户喝咖啡', '用户不喝咖啡', '用户每天喝1杯咖啡', '用户每天喝2杯咖啡'], 1)]
        self.assertEqual(len(memory.recall(self.store, '咖啡')), 4)

    def test_zero_limit_returns_no_context(self):
        self.assertEqual(memory.recall(self.store, '音乐', top_k=0), [])
        self.store.candidates_for_recall.assert_not_called()


class QuotedIntent(unittest.TestCase):
    def plan(self, text):
        return language.plan(text, pref=language.DEFAULTS)

    def test_quoted_no_advice_does_not_override_request(self):
        p = self.plan('他说“不要建议，先听我说”，你觉得是什么意思？')
        self.assertEqual(p['kind'], 'answer')
        self.assertFalse(p['no_advice'])

    def test_quoted_correction_is_not_our_mistake(self):
        self.assertEqual(self.plan('她说“你理解错了”，这句话怎么回答？')['kind'], 'answer')

    def test_own_no_advice_is_honored(self):
        self.assertEqual(self.plan('先听我说，不要建议')['kind'], 'listen')

    def test_own_correction_is_honored(self):
        self.assertEqual(self.plan('你理解错了，我说的是音乐')['kind'], 'correction')

    def test_small_success_gets_celebration_without_invented_struggle(self):
        for text in ('刚做完一道很难的数学题，有点开心。', '我终于想通了那个步骤。'):
            self.assertEqual(self.plan(text)['kind'], 'celebrate')
            guard = language.turn_guard(text)
            self.assertIn('不自行补写', guard)
            self.assertIn('不追问题目类别', guard)

    def test_direct_answer_and_topic_switch_stay_near_turn(self):
        self.assertIn('不顺带复述', language.turn_guard('蓝色的是圆形吗？'))
        self.assertIn('不再回顾旧话题', language.turn_guard('我们换个话题，今天解出了那道题。'))


if __name__ == '__main__':
    unittest.main()
