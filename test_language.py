"""表达升级回归：保留原文、独立偏好、逐轮话意与流式链路。"""
import json
import unittest
from unittest.mock import patch
from app import language as lang, companion_hub
import test_companion


class Language(unittest.TestCase):
    setUp = test_companion.Companion.setUp
    tearDown = test_companion.Companion.tearDown

    def test_short_acknowledgments_are_not_negative(self):
        for text in ('嗯','哦。','好呀','行','知道啦'):
            p=lang.plan(text);self.assertEqual(p['kind'],'acknowledge',text);self.assertFalse(p['allow_question'])

    def test_closure_does_not_pull_back_user(self):
        for text in ('我去洗澡了，晚点再聊','我要睡了','我先忙会儿','拜拜'):
            p=lang.plan(text);self.assertEqual(p['kind'],'closure');self.assertFalse(p['allow_question'])

    def test_listen_suppresses_advice_and_question(self):
        for text in ('今天被同事抢功劳了，先听我说。','我不需要安慰，陪我待着。','不要分析，我先说。'):
            p=lang.plan(text);self.assertEqual(p['kind'],'listen');self.assertFalse(p['allow_question']);self.assertTrue(p['no_advice'])

    def test_correction_does_not_continue_assumed_emotion(self):
        p=lang.plan('你理解错了，我不紧张，就是跟你说一声');self.assertEqual(p['kind'],'correction');self.assertFalse(p['allow_question'])

    def test_answer_and_detail_preserve_information(self):
        self.assertEqual(lang.plan('你更喜欢哪个颜色？')['kind'],'answer')
        p=lang.plan('详细解释为什么月亮每天升起时间不同，举个例子');self.assertEqual(p['kind'],'explain');self.assertIn('充分',p['length'])
        p=lang.plan('为什么月亮每天升起时间不同？一句话说明');self.assertIn('严格',p['length'])

    def test_hub_length_and_voice_do_not_overrule_explicit_detail(self):
        p=lang.plan('详细讲讲月相，一步一步',voice_mode=True,hub_length='short');self.assertIn('充分',p['length'])
        self.assertIn('一口气',lang.plan('今天随便聊聊',voice_mode=True)['length'])

    def test_question_streak_stops_interrogation(self):
        turns=[{'role':'assistant','content':'在画什么呀？'},{'role':'user','content':'猫'},{'role':'assistant','content':'什么颜色呢'}]
        p=lang.plan('橘色的，特别胖哈哈',turns);self.assertEqual(p['history']['question_streak'],2);self.assertFalse(p['allow_question'])
        turns.append({'role':'assistant','content':'胖橘，难怪这么有分量。'})
        self.assertEqual(lang.plan('确实哈哈',turns)['history']['question_streak'],0)

    def test_filler_counts_repeated_turns_not_single_occurrences(self):
        turns=[{'role':'assistant','content':'哈哈哈哈'}]
        self.assertNotIn('哈哈',lang.analyze_history(turns)['overused_words'])
        turns.append({'role':'assistant','content':'诶哈哈，今天也懒懒的'})
        self.assertIn('哈哈',lang.analyze_history(turns)['overused_words'])

    def test_repetition_statistics_exclude_user_words(self):
        turns=[{'role':'user','content':'哈哈懒懒哈哈'}]*4
        self.assertEqual(lang.analyze_history(turns)['overused_words'],[])

    def test_long_term_style_requires_unquoted_explicit_request(self):
        cases={'以后少追问':'questions','不要用表情':'emoji','别老是诶、哈哈、嘛，正常说话就好':'colloquial'}
        for text,key in cases.items():self.assertIn(key,lang.explicit_preference(text))
        for text in ('他说以后少追问','如果我说不要用表情呢','“不要用表情”这句话怎么翻译','不要改变我的性格','我心情不好'):
            self.assertEqual(lang.explicit_preference(text),{},text)

    def test_preference_recovery(self):
        lang.observe_request('以后少追问');self.assertEqual(lang.preferences()['questions'],'rare')
        lang.observe_request('可以恢复自然追问');self.assertEqual(lang.preferences()['questions'],'relaxed')
        lang.observe_request('不要用表情');self.assertEqual(lang.preferences()['emoji'],'off')
        lang.observe_request('允许偶尔一个表情');self.assertEqual(lang.preferences()['emoji'],'sparse')

    def test_preferences_never_write_persona_config_or_chat(self):
        config=self.cfg.snapshot();message=self.store.add_message('user','不能改变的原文')
        lang.observe_request('以后少追问');lang.update_preferences({'colloquial':'plain'})
        self.assertEqual(config,self.cfg.snapshot());self.assertEqual(self.store.get_message(message['id'])['content'],message['content'])
        self.assertEqual(self.store.count_messages(),1)

    def test_revisions_append_and_idempotence(self):
        lang.update_preferences({'emoji':'off'});lang.update_preferences({'emoji':'off'})
        self.assertEqual(lang.overview()['revisions'],1)
        lang.update_preferences({'emoji':'sparse'});self.assertEqual(lang.overview()['revisions'],2)
        conn=lang.database();rows=conn.execute('SELECT preferences FROM revisions ORDER BY id').fetchall();conn.close()
        self.assertEqual(json.loads(rows[0][0])['emoji'],'off')

    def test_validation_rejects_personality_and_malformed_patches(self):
        for data in ({'persona':'different'},{'questions':True},{'emoji':['off']},{'colloquial':'flirty'},[],None):
            with self.assertRaises(ValueError):lang.update_preferences(data)
        self.assertEqual(lang.overview()['revisions'],0)

    def test_streaming_no_extra_model_call_or_rewrite(self):
        self.llm.stream.return_value=iter(['明白，','那就不安排事了。'])
        events=list(self.agent.chat_stream('嗯'))
        self.assertEqual(''.join(e['text'] for e in events if e['type']=='delta'),'明白，那就不安排事了。')
        self.llm.stream.assert_called_once();self.llm.complete.assert_not_called()
        payload=self.llm.stream.call_args.args[0];self.assertIn('本轮语言表达',payload[0]['content']);self.assertIn('不以追问收尾',payload[0]['content'])
        self.assertEqual(payload[-1]['content'],'嗯')

    def test_style_request_applies_on_same_reply(self):
        list(self.agent.chat_stream('以后少追问，不要用表情'))
        self.assertEqual(lang.preferences()['questions'],'rare');self.assertEqual(lang.preferences()['emoji'],'off')
        content=self.llm.stream.call_args.args[0][0]['content'];self.assertIn('不用表情符号',content);self.assertIn('从这句起直接按要求说',content)

    def test_diagnostic_does_not_change_production_style(self):
        self.cfg.update({'experience':{'enabled':False}},persist=False)
        with patch.object(lang,'observe_request') as observe,patch.object(lang,'prompt') as prompt:
            list(self.agent.chat_stream('以后少追问'));observe.assert_not_called();prompt.assert_not_called()

    def test_proactive_uses_original_skip_rule_and_style(self):
        self.llm.complete.return_value='SKIP'
        self.assertIsNone(self.agent.proactive_message('followup','之前聊过面试'))
        payload=self.llm.complete.call_args.args[0];self.assertIn('本轮语言表达',payload[0]['content']);self.assertIn('仍返回SKIP',payload[0]['content'])

    def test_voice_instructions_without_emoji(self):
        text=lang.prompt('我刚吃完饭',voice_mode=True);self.assertIn('不用表情',text);self.assertIn('适合一口气',text)

    def test_no_predefined_answer_or_fabricated_identity(self):
        for text in ('你好','我想你','我好难过','你是谁'):
            prompt=lang.prompt(text);self.assertIn('原设定为准',prompt);self.assertNotIn('你是一个真实人类',prompt)

    def test_reunion_does_not_interrogate_or_invent_waiting(self):
        for text in ('我回来啦。','可乐，我到家了','回来了！'):
            p=lang.plan(text);self.assertEqual(p['kind'],'reunion');self.assertFalse(p['allow_question'])
        self.assertIn('不查问去向',lang.prompt('我回来了'))
        self.assertEqual(lang.plan('我回来了，今天好累')['kind'],'care')

    def test_negated_feeling_is_not_assumed_distress(self):
        for text in ('我不难过了','我已经不紧张了','我没有压力','我不想哭了'):
            self.assertNotEqual(lang.plan(text)['kind'],'care',text)
        self.assertEqual(lang.plan('我不紧张，但还是觉得委屈')['kind'],'care')

    def test_quoted_mood_and_goodbye_do_not_become_user_state(self):
        for text in ('他刚说“晚安”','我在读一句“好累想哭”','她说晚安了'):
            self.assertNotIn(lang.plan(text)['kind'],('closure','care'),text)
        self.assertEqual(lang.plan('我说了“晚安”，但现在好委屈')['kind'],'care')
        self.assertNotEqual(lang.plan('我不想睡，陪我聊会儿')['kind'],'closure')

    def test_current_intent_guard_is_near_user_turn(self):
        list(self.agent.chat_stream('他说“晚安”就走了，我还想聊会儿。'))
        messages=self.llm.stream.call_args.args[0]
        self.assertIn('不是用户向你道别',messages[-2]['content'])
        self.assertEqual(messages[-1]['role'],'user')
        self.assertIn('不说“白担心了”',lang.turn_guard('我已经不紧张了'))
        self.assertIn('不报告自己的懒或累',lang.turn_guard('我回来啦。'))

    def test_empty_model_reply_reports_recoverable_status(self):
        self.llm.stream.return_value=iter([])
        done=next(e for e in self.agent.chat_stream('随便聊聊') if e['type']=='done')
        self.assertEqual(done['reply_status'],'empty')
        self.assertTrue(self.store.get_message(done['message']['id']))

    def test_partial_model_failure_preserves_text_and_reports_status(self):
        from app.llm import LLMError
        def broken():
            yield '已经收到的一句话。'
            raise LLMError('temporary connection error')
        self.llm.stream.return_value=broken()
        done=next(e for e in self.agent.chat_stream('随便聊聊') if e['type']=='done')
        self.assertEqual(done['reply_status'],'interrupted')
        self.assertEqual(done['message']['content'],'已经收到的一句话。')


if __name__=='__main__':unittest.main()
