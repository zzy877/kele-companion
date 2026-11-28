"""Call failures and repetition use isolated stores and simulated services."""
import threading
import unittest
from unittest.mock import Mock, patch
from app.conversation_flow import stream_reply, repeated_prefix
from app.llm import LLMError
import test_companion


class StreamingRecovery(unittest.TestCase):
    def setUp(self):
        self.llm=Mock(available=True)
        self.llm.stream.return_value=iter(['这句先接着聊。'])
        self.messages=[{'role':'system','content':'保留原来的身份和关系。'}, {'role':'user','content':'今天怎么样？'}]

    def call(self,**kw):
        return list(stream_reply(self.llm,None,self.messages,**kw))

    def test_call_image_failure_recovers_without_claiming_to_see(self):
        self.messages[-1]['content']='你能看见画面吗？'
        with patch('app.conversation_flow.vision.stream_reply',side_effect=LLMError('timeout')):
            events=self.call(image=b'image',source='call')
        self.assertEqual([e['text'] for e in events if e['type']=='text'],['这句先接着聊。'])
        self.assertEqual(events[0]['type'],'notice')
        self.assertIn('没有可用的实时视觉结论',self.llm.stream.call_args.args[0][-2]['content'])
        self.assertEqual(self.messages[0]['content'],'保留原来的身份和关系。')
        self.llm.stream.assert_called_once()

    def test_empty_call_image_also_recovers(self):
        self.messages[-1]['content']='你能看见画面吗？'
        with patch('app.conversation_flow.vision.stream_reply',return_value=iter([])):
            self.assertTrue(any(e['type']=='notice' for e in self.call(image=b'i',source='call')))
        self.llm.stream.assert_called_once()

    def test_partial_visual_observation_is_discarded_before_fallback(self):
        self.messages[-1]['content']='你能看见画面吗？'
        def broken():
            yield '我已经接到这句话了。'
            raise LLMError('disconnected')
        with patch('app.conversation_flow.vision.stream_reply',return_value=broken()):
            events=self.call(image=b'i',source='call')
        self.assertEqual([e['text'] for e in events if e['type']=='text'],['这句先接着聊。'])
        self.assertEqual(events[0]['type'],'notice')
        self.llm.stream.assert_called_once()

    def test_cancel_never_calls_fallback(self):
        self.messages[-1]['content']='你能看见画面吗？'
        cancel=threading.Event();cancel.set()
        with patch('app.conversation_flow.vision.stream_reply',side_effect=LLMError('timeout')) as visual:
            # Pre-cancelled turns now stop before either remote provider is touched.
            self.assertEqual(self.call(image=b'i',source='call',cancel=cancel),[])
            visual.assert_not_called()
        self.llm.stream.assert_not_called()

    def test_ordinary_call_chat_uses_original_model_without_visual_detour(self):
        with patch('app.conversation_flow.vision.stream_reply') as visual:
            self.call(image=b'i',source='call')
        visual.assert_not_called();self.llm.stream.assert_called_once()
        self.assertIn('未调用视觉服务',self.llm.stream.call_args.args[0][-2]['content'])

    def test_visual_facts_go_to_original_conversation_model(self):
        self.messages[-1]['content']='蓝色的是正方形吗？画面里是什么？'
        with patch('app.conversation_flow.vision.stream_reply',return_value=iter(['蓝色的圆形，红色的正方形。'])) as visual:
            events=self.call(image=b'i',source='call')
        visual.assert_called_once();self.llm.stream.assert_called_once()
        self.assertEqual(visual.call_args.kwargs['source'],'observation')
        self.assertIn('蓝色的圆形',self.llm.stream.call_args.args[0][-2]['content'])
        self.assertNotIn('蓝色的圆形',''.join(e['text'] for e in events))

    def test_shared_image_failure_is_not_misreported_as_a_call(self):
        with patch('app.conversation_flow.vision.stream_reply',side_effect=LLMError('timeout')):
            with self.assertRaises(LLMError):self.call(image=b'i',source='attachment')
        self.llm.stream.assert_not_called()

    def test_repeated_opening_retries_once_before_publish(self):
        old='你这副眼镜反光得跟个小灯泡似的，笑起来眼睛都亮了。'
        self.llm.stream.side_effect=[iter([old]),iter(['帅呀，今天看着很精神。'])]
        events=self.call(turns=[{'role':'assistant','content':old}])
        self.assertEqual(''.join(e['text'] for e in events),'帅呀，今天看着很精神。')
        self.assertEqual(self.llm.stream.call_count,2)
        self.assertIn('尚未发出',self.llm.stream.call_args.args[0][-2]['content'])

    def test_retry_is_bounded_even_if_model_keeps_repeating(self):
        old='你这副眼镜反光得跟个小灯泡似的，笑起来眼睛都亮了。'
        self.llm.stream.side_effect=lambda *_:iter([old])
        self.assertEqual(len(self.call(turns=[{'role':'assistant','content':old}])),1)
        self.assertEqual(self.llm.stream.call_count,2)

    def test_repeated_prefix_is_detected_with_single_character_chunks(self):
        old='你这副眼镜反光得跟个小灯泡似的，笑起来眼睛都亮了。'
        self.llm.stream.side_effect=[iter(old),iter('帅呀，今天看着很精神。')]
        result=self.call(turns=[{'role':'assistant','content':old}])
        self.assertEqual(''.join(e['text'] for e in result),'帅呀，今天看着很精神。')
        self.assertEqual(self.llm.stream.call_count,2)

    def test_short_first_question_does_not_bypass_repetition_check(self):
        old='诶～这画面怎么像在玩贪吃蛇？绿色的圆，还有倒计时，该不会是刚打完一局吧？'
        self.llm.stream.side_effect=[iter(old),iter('这题终于想通了，确实很值得开心呀。')]
        events=self.call(turns=[{'role':'assistant','content':old}])
        self.assertEqual(''.join(e['text'] for e in events),'这题终于想通了，确实很值得开心呀。')
        self.assertEqual(self.llm.stream.call_count,2)

    def test_explicit_quote_request_does_not_force_variation(self):
        old='你这副眼镜反光得跟个小灯泡似的，笑起来眼睛都亮了。'
        self.messages[-1]['content']='原样复述刚才那句话。'
        self.llm.stream.return_value=iter(old)
        self.assertEqual(''.join(e['text'] for e in self.call(turns=[{'role':'assistant','content':old}])),old)
        self.llm.stream.assert_called_once()

    def test_retry_removes_only_matching_assistant_examples_from_request(self):
        old='你这副眼镜反光得跟个小灯泡似的，笑起来眼睛都亮了。'
        self.messages.insert(1,{'role':'assistant','content':old})
        self.messages.insert(2,{'role':'user','content':'刚才的消息原文要保留。'})
        self.llm.stream.side_effect=[iter(old),iter('这次先直接答你。')]
        self.call(turns=[{'role':'assistant','content':old}])
        retry=self.llm.stream.call_args.args[0]
        self.assertNotIn(old,[m['content'] for m in retry])
        self.assertIn(old,[m['content'] for m in self.messages])
        self.assertIn('刚才的消息原文要保留。',[m['content'] for m in retry])

    def test_short_factual_and_user_quoted_content_not_rewritten(self):
        for value in ['帅呀。','今天是2026年10月15日，星期四。']:
            self.assertFalse(repeated_prefix(value,[{'role':'assistant','content':value}]))
        text='你这副眼镜反光得跟个小灯泡似的，笑起来眼睛都亮了。'
        self.assertFalse(repeated_prefix(text,[{'role':'user','content':text}]))
        self.assertFalse(repeated_prefix(text,[{'role':'assistant','source':'shared_story','content':text}]))

    def test_filter_keeps_incremental_delivery_after_first_clause(self):
        self.llm.stream.return_value=iter(['第一句话。','后面一小段','接着来。'])
        self.assertEqual([e['text'] for e in self.call()],['第一句话。','后面一小段','接着来。'])


class Integration(unittest.TestCase):
    setUp=test_companion.Companion.setUp
    tearDown=test_companion.Companion.tearDown

    def test_call_fallback_saves_one_user_and_one_assistant(self):
        self.llm.stream.return_value=iter(['刚刚这次画面没看清，你说的那件事我听着呢。'])
        with patch('app.vision.stream_reply',side_effect=LLMError('timeout')):
            events=list(self.agent.chat_stream('你能看见画面吗？',image_data=b'i',vision_note='当前是视频通话。',voice_mode=True))
        self.assertEqual(self.store.count_messages(),2)
        self.assertEqual(events[-1]['reply_status'],'completed')
        self.assertTrue(any(e['type']=='notice' for e in events))

    def test_old_failure_placeholders_stay_in_storage_but_not_model_history(self):
        original=self.store.add_message('assistant','（这次回复已停止）')
        messages,_,_=self.agent.build_messages('我们接着聊吧')
        self.assertNotIn(original['content'],[m['content'] for m in messages])
        self.assertEqual(self.store.get_message(original['id'])['content'],original['content'])

    def test_latest_turn_guard_answers_directly_and_varies_opening(self):
        self.store.add_message('assistant','诶～你这眼镜反光得跟个小灯似的。')
        self.store.add_message('assistant','诶～你这眼镜反光得跟个小灯似的，真亮。')
        list(self.agent.chat_stream('我帅不帅？'))
        prompt=self.llm.stream.call_args.args[0][-2]['content']
        self.assertIn('先直接回应外貌评价问题',prompt)
        self.assertIn('最近重复开场',prompt)


if __name__=='__main__':unittest.main()
