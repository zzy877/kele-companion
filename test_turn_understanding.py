import unittest
from app import turn_understanding as t
from app.util_time import now


class Understanding(unittest.TestCase):
    def turns(self, source='chat'):
        return [dict(role='user',content='今天想聊音乐',created_at=now().isoformat()),
                dict(role='assistant',content='想先听爵士吗？',source=source)]

    def test_repair(self):
        self.assertTrue(t.plan('你理解错了，我说的是明天')['repair'])
        self.assertIn('不擅自改写旧记忆',t.prompt('我说的是明天'))

    def test_quoted_repair_is_not_own(self):
        self.assertFalse(t.plan('“你理解错了”这句话很常见')['repair'])

    def test_multiple_questions(self):
        self.assertEqual(len(t.plan('你在干嘛？今天画了什么？')['questions']),2)
        self.assertIn('不漏掉后半句',t.prompt('你在干嘛？今天画了什么？'))

    def test_quoted_questions_ignored(self):
        self.assertEqual(t.plan('他说“你好吗？你在干嘛？”')['questions'],[])

    def test_short_answer_attributed(self):
        turns=self.turns();copy=repr(turns)
        self.assertEqual(t.plan('好的',turns)['short_answer']['assistant_question'],'想先听爵士吗？')
        self.assertEqual(repr(turns),copy)

    def test_saved_current_turn(self):
        turns=self.turns()+[dict(role='user',content='不要')]
        self.assertEqual(t.plan('不要',turns)['short_answer']['user_answer'],'不要')

    def test_short_answer_is_not_permission(self):
        self.assertIn('不等于同意下载',t.prompt('好',self.turns()))

    def test_no_binding_to_fiction_or_proactive(self):
        for source in ('shared_story','proactive','test'):
            self.assertIsNone(t.plan('好',self.turns(source))['short_answer'])

    def test_no_binding_without_recent_user_evidence(self):
        self.assertIsNone(t.plan('好',[dict(role='assistant',content='出门吗？')])['short_answer'])

    def test_no_binding_to_old_question(self):
        turns=self.turns()+[dict(role='user',content='今天下雨了')]
        self.assertIsNone(t.plan('好',turns)['short_answer'])

    def test_mixed_emotions(self):
        self.assertTrue(t.plan('很期待，但又有点紧张')['mixed'])
        self.assertFalse(t.plan('他说期待但是害怕')['mixed'])
        self.assertFalse(t.plan('很期待，但是我已经不紧张了')['mixed'])
        self.assertFalse(t.plan('没有开心，又有点担心')['mixed'])

    def test_neutral_has_no_extra_prompt(self):
        self.assertEqual(t.prompt('今天吃了面条'), '')
