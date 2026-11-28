"""Isolated capability probes: language, repetition and explicit quote continuity."""
import unittest
from app import language, turn_understanding, conversation_flow, reply_references
import test_companion


class LanguageProbes(unittest.TestCase):
    def plan(self, text):
        return language.plan(text, pref=language.DEFAULTS)

    def test_numeric_prose_is_still_repetition(self):
        text = '先休息5分钟吧，等心情平复一点再慢慢想今天这件事，我会陪你一起聊。'
        self.assertTrue(conversation_flow.repeated_prefix(text, [dict(role='assistant', content=text)]))

    def test_short_factual_numbers_are_not_repetition(self):
        text = '结果是42。'
        self.assertFalse(conversation_flow.repeated_prefix(text, [dict(role='assistant', content=text)]))

    def test_numeric_tables_are_not_prose_repetition(self):
        text = '1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18'
        self.assertFalse(conversation_flow.repeated_prefix(text, [dict(role='assistant', content=text)]))

    def test_explicit_repeat_does_not_retry(self):
        from unittest.mock import Mock
        text = '先休息5分钟吧，等心情平复一点再慢慢想今天这件事。'
        llm = Mock(); llm.stream.return_value = iter([text])
        events = list(conversation_flow.stream_reply(llm, None, [dict(role='user', content='逐字重复这句')],
                      turns=[dict(role='assistant', content=text)]))
        self.assertEqual(''.join(e['text'] for e in events), text)
        llm.stream.assert_called_once()

    def test_no_comfort_does_not_cancel_requested_solution(self):
        self.assertEqual(self.plan('不要泛泛安慰，告诉我具体怎么办')['kind'], 'answer')

    def test_listen_request_still_respected(self):
        self.assertEqual(self.plan('不要分析也不用给建议，先听我说')['kind'], 'listen')

    def test_explicit_no_advice_wins_over_rhetorical_question(self):
        self.assertEqual(self.plan('我该怎么办呢，先不要给建议，听我说就好')['kind'], 'listen')

    def test_quoted_detail_is_not_current_request(self):
        self.assertNotIn('充分', self.plan('他说“详细解释为什么”，我只是转述这句')['length'])

    def test_light_single_sentence_does_not_prompt_question(self):
        p=self.plan('今天随便轻松聊一句吧，不聊考试了。')
        self.assertFalse(p['allow_question']);self.assertIn('严格',p['length'])

    def test_curly_single_quote_goodbye_is_not_own(self):
        self.assertNotEqual(self.plan('她说‘晚安’，这句话有点温柔')['kind'], 'closure')

    def test_unpunctuated_questions(self):
        self.assertEqual(len(turn_understanding.plan('你今天画了什么，明天想看什么')['questions']), 2)

    def test_reported_quote_does_not_hide_own_question(self):
        self.assertEqual(len(turn_understanding.plan('他说“明天再说”，你喜欢什么颜色？为什么喜欢？')['questions']), 2)

    def test_unquoted_reported_question_is_not_own(self):
        self.assertEqual(turn_understanding.plan('他说你怎么不来')['questions'], [])

    def test_recurring_endings_detected(self):
        turns = [dict(role='assistant', content='今天慢慢聊，你想说我就听着。'),
                 dict(role='assistant', content='这件事确实突然，你想说我就听着。')]
        self.assertTrue(language.analyze_history(turns).get('repeated_endings'))


class QuoteProbes(unittest.TestCase):
    setUp = test_companion.Companion.setUp
    tearDown = test_companion.Companion.tearDown

    def test_explicit_target_not_hijacked_by_latest_user(self):
        target = self.store.add_message('user', '那天我只是打算画蓝色鲸鱼，还没开始。')
        self.store.add_message('assistant', '记得，是打算。')
        self.store.add_message('user', '现在换个话题，我刚吃了面。')
        self.llm.stream.return_value = iter(['你引用的是打算画蓝色鲸鱼，还没开始。'])
        events = list(self.agent.chat_stream('我刚才说了什么？', reply_to=target['id']))
        answer = next(e['message']['content'] for e in events if e['type'] == 'done')
        self.assertIn('鲸鱼', answer)
        self.llm.stream.assert_not_called()

    def test_quote_recall_attributes_assistant_and_fiction(self):
        target=self.store.add_message('assistant','故事里鲸鱼会飞',source='shared_story')
        text=reply_references.quote_reply('这句话说了什么？',target)
        self.assertIn('我当时说的',text);self.assertIn('虚构故事',text)

    def test_quote_does_not_replace_open_ended_question(self):
        target=self.store.add_message('user','我只是打算画画')
        self.assertIsNone(reply_references.quote_reply('为什么当时这么说？',target))

    def test_older_than_200_quote_links_are_retrievable(self):
        target = self.store.add_message('user', '不能丢失的引用原话')
        ids = []
        for n in range(205):
            msg = self.store.add_message('user', f'引用第{n}次')
            reply_references.attach(msg, target); ids.append(msg['id'])
        data = reply_references.listing(self.store, message_ids=[ids[0]])
        self.assertEqual(data['references'][str(ids[0])]['content'], target['content'])

    def test_reference_lookup_bounded_and_validated(self):
        for ids in ([True], [-1], ['1'], list(range(1, 202))):
            with self.assertRaises(ValueError): reply_references.listing(self.store, message_ids=ids)

    def test_id_lookup_does_not_cross_conversations(self):
        target = self.store.add_message('user', '旧对话')
        msg = self.store.add_message('user', '引用'); reply_references.attach(msg, target)
        self.store.new_conversation()
        self.assertEqual(reply_references.listing(self.store, message_ids=[msg['id']])['references'], {})
