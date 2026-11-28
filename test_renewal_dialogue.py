import unittest
from app import turn_understanding as t
from app.util_time import now

class DialoguePractice(unittest.TestCase):
    def turns(self, content='1. 聊电影\n2. 说说今天画的画', source='chat'):
        return [dict(role='user',content='想聊轻松的',created_at=now().isoformat()),
                dict(role='assistant',content=content,source=source)]
    def test_negated_mood(self):
        self.assertIn('只是累',t.prompt('我不难过，只是累了'))
    def test_time_change(self):
        self.assertIn('现在已经不紧张',t.prompt('我以前紧张，但我现在已经不紧张了'))
    def test_quote_is_not_current_feeling(self):
        self.assertEqual(t.subject_frames('他说“我不难过，只是累了”'),[])
    def test_hypothetical_is_not_fact(self):
        self.assertEqual(t.subject_frames('如果我不难过，只是累，你会怎么说'),[])
    def test_numbered_choice(self):
        self.assertEqual(t.choice_reference('第二个吧',self.turns()),{'number':2,'selected':'说说今天画的画'})
    def test_saved_choice(self):
        turns=self.turns()+[dict(role='user',content='第二个吧')]
        original=repr(turns);self.assertEqual(t.choice_reference('第二个吧',turns)['number'],2);self.assertEqual(repr(turns),original)
    def test_unknown_choice(self):
        self.assertIsNone(t.choice_reference('第五个',self.turns()))
    def test_nonsequential_list(self):
        self.assertIsNone(t.choice_reference('第二个',self.turns('1. 电影\n3. 音乐')))
    def test_proactive_not_bound(self):
        self.assertIsNone(t.choice_reference('第二个',self.turns(source='proactive')))
    def test_no_question_stale_binding(self):
        turns=self.turns()+[dict(role='user',content='换个话题')]
        self.assertIsNone(t.choice_reference('第二个',turns))
    def test_choice_never_permission(self):
        self.assertIn('不等于授予下载',t.prompt('第二个',self.turns()))
    def test_quotes_do_not_resolve(self):
        self.assertIsNone(t.choice_reference('他说“第二个”',self.turns()))
