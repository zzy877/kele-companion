"""Fifth evaluation: stream loss, request scope, calendar dates and wish exhaustion."""
import threading,unittest
from datetime import datetime,timedelta,timezone
from unittest.mock import Mock,patch
import test_companion
from app import conversation_flow as flow,language,memory,self_life,util_time
from app.llm import LLMError

OLD='这件事情可以慢慢处理，先把眼前能做好的部分稳稳做好，剩下的我们再一起想。'

class Streams(unittest.TestCase):
 def setUp(self):
  self.llm=Mock(available=True)
  self.messages=[dict(role='system',content='保留人格'),dict(role='user',content='今天聊点新的。')]
  self.turns=[dict(role='assistant',content=OLD)]
 def call(self,**kw):return list(flow.stream_reply(self.llm,None,self.messages,turns=self.turns,**kw))
 def test_safe_buffer_survives_provider_disconnect(self):
  def broken():
   yield '这次先把水喝了。'
   raise LLMError('synthetic_disconnect')
  self.llm.stream.return_value=broken();events=[]
  with self.assertRaises(LLMError):
   for event in flow.stream_reply(self.llm,None,self.messages,turns=self.turns):events.append(event)
  self.assertEqual(''.join(e['text'] for e in events if e['type']=='text'),'这次先把水喝了。')
 def test_duplicate_buffer_does_not_escape_on_disconnect(self):
  def broken():
   yield OLD[:18]
   raise LLMError('synthetic_disconnect')
  self.llm.stream.return_value=broken();events=[]
  with self.assertRaises(LLMError):
   for event in flow.stream_reply(self.llm,None,self.messages,turns=self.turns):events.append(event)
  self.assertEqual(events,[])
 def test_empty_first_stream_retries_once(self):
  self.llm.stream.side_effect=[iter([]),iter(['这次收到了。'])]
  self.assertEqual(''.join(e['text'] for e in self.call() if e['type']=='text'),'这次收到了。')
  self.assertEqual(self.llm.stream.call_count,2)
 def test_whitespace_stream_retries_once(self):
  self.llm.stream.side_effect=[iter([' ','\n']),iter(['接着聊吧。'])]
  self.assertEqual(''.join(e['text'] for e in self.call() if e['type']=='text'),'接着聊吧。')
  self.assertEqual(self.llm.stream.call_count,2)
 def test_repeated_empty_stream_has_finite_budget(self):
  self.llm.stream.side_effect=lambda *_:iter([])
  self.assertEqual(self.call(),[]);self.assertEqual(self.llm.stream.call_count,2)
 def test_cancelled_empty_stream_never_retries(self):
  cancel=threading.Event()
  def empty():
   cancel.set()
   yield from ()
  self.llm.stream.return_value=empty()
  self.assertEqual(self.call(cancel=cancel),[]);self.llm.stream.assert_called_once()
 def test_denying_exact_repeat_keeps_duplicate_guard(self):
  self.messages[-1]['content']='不要原样复述，换种说法。'
  self.llm.stream.side_effect=[iter([OLD]),iter(['先从你眼前这件事说起。'])]
  self.assertEqual(''.join(e['text'] for e in self.call()),'先从你眼前这件事说起。')
  self.assertEqual(self.llm.stream.call_count,2)
 def test_reported_repeat_request_does_not_disable_guard(self):
  self.messages[-1]['content']='室友说“原样复述”，我想聊点别的。'
  self.llm.stream.side_effect=[iter([OLD]),iter(['那就接你现在想聊的。'])]
  self.assertEqual(''.join(e['text'] for e in self.call()),'那就接你现在想聊的。')
 def test_requested_exact_quote_still_preserved(self):
  self.messages[-1]['content']='请原样复述刚才那句话。'
  self.llm.stream.return_value=iter([OLD]);self.assertEqual(''.join(e['text'] for e in self.call()),OLD)
  self.llm.stream.assert_called_once()
 def test_rewrite_then_empty_does_not_add_third_request(self):
  self.llm.stream.side_effect=[iter([OLD]),iter([])]
  self.assertEqual(self.call(),[]);self.assertEqual(self.llm.stream.call_count,2)
 def test_empty_then_duplicate_stays_within_two_requests(self):
  self.llm.stream.side_effect=[iter([]),iter([OLD])]
  self.call();self.assertEqual(self.llm.stream.call_count,2)

class VisionIntent(unittest.TestCase):
 def test_code_on_visible_screen_can_still_request_frame(self):
  self.assertTrue(flow.needs_call_vision('看看屏幕上的代码。'))
 def test_camera_settings_question_does_not_inspect_frame(self):
  self.assertFalse(flow.needs_call_vision('摄像头怎么打开？'))
 def test_camera_troubleshooting_does_not_inspect_frame(self):
  self.assertFalse(flow.needs_call_vision('摄像头黑屏应该怎么修复？'))
 def test_text_review_does_not_inspect_camera(self):
  self.assertFalse(flow.needs_call_vision('看看这段文字怎么改。'))
 def test_code_review_does_not_inspect_camera(self):
  self.assertFalse(flow.needs_call_vision('帮我看看这段代码哪里错了。'))
 def test_current_scene_request_after_settings_still_inspects(self):
  self.assertTrue(flow.needs_call_vision('摄像头怎么设置？不过现在先看看我手里拿着什么。'))
 def test_current_appearance_still_inspects(self):
  self.assertTrue(flow.needs_call_vision('看看我今天的发型。'))
 def test_procedural_call_does_not_contact_vision_provider(self):
  llm=Mock();llm.stream.return_value=iter(['可以在设置里选摄像头。'])
  with patch('app.conversation_flow.vision.stream_reply') as observer:
   list(flow.stream_reply(llm,None,[dict(role='system',content='原人格'),dict(role='user',content='摄像头怎么打开？')],image=b'synthetic',source='call'))
  observer.assert_not_called()

class Preferences(unittest.TestCase):
 def test_denied_restore_does_not_enable_questions(self):
  self.assertEqual(language.explicit_preference('以后不要恢复自然追问。'),{})
 def test_denied_restore_does_not_enable_emoji(self):
  self.assertEqual(language.explicit_preference('以后不要恢复少量表情。'),{})
 def test_denied_permission_does_not_enable_colloquial(self):
  self.assertEqual(language.explicit_preference('以后不允许自然口语。'),{})
 def test_affirmative_restore_is_still_honored(self):
  self.assertEqual(language.explicit_preference('以后可以恢复自然追问。'),{'questions':'relaxed'})
 def test_negative_then_new_affirmative_clause_wins(self):
  self.assertEqual(language.explicit_preference('不要恢复少量表情。不过以后可以恢复少量表情。'),{'emoji':'sparse'})

class Calendar(unittest.TestCase):
 def anchor(self):return datetime(2026,10,16,17,0,tzinfo=timezone(timedelta(hours=8)))
 def due(self,text):return memory._extract_due_at(text,self.anchor())
 def test_full_chinese_date_keeps_named_day(self):
  self.assertEqual(self.due('2026年11月1日下午三点面试'),self.anchor().replace(month=11,day=1,hour=15))
 def test_iso_date_keeps_named_day(self):
  self.assertEqual(self.due('2026-11-01 15:30开会'),self.anchor().replace(month=11,day=1,hour=15,minute=30))
 def test_short_date_rolls_into_next_year(self):
  self.assertEqual(self.due('1月2日上午九点开会'),self.anchor().replace(year=2027,month=1,day=2,hour=9))
 def test_explicit_past_date_is_not_turned_into_tomorrow(self):
  self.assertEqual(self.due('2026年1月2日下午三点的约定'),self.anchor().replace(month=1,day=2,hour=15))
 def test_invalid_date_is_not_given_plausible_clock(self):
  self.assertIsNone(self.due('2026年2月30日下午三点开会'))
 def test_explicit_leap_day_is_validated(self):
  self.assertEqual(self.due('2028年2月29日上午九点开会'),self.anchor().replace(year=2028,month=2,day=29,hour=9))
 def test_named_midnight_applies_after_absolute_date(self):
  self.assertEqual(self.due('2026年11月1日晚上十二点开会'),self.anchor().replace(month=11,day=2,hour=0))
 def test_absolute_date_without_clock_uses_nine(self):
  self.assertEqual(self.due('2026年11月1日面试'),self.anchor().replace(month=11,day=1,hour=9))
 def test_date_expiration_uses_named_date(self):
  self.assertEqual(memory._expiry_for('commitment','2026年11月1日下午三点面试',self.anchor()),self.anchor().replace(month=11,day=1,hour=18))
 def test_relative_time_remains_supported(self):
  self.assertEqual(self.due('明天下午三点面试'),self.anchor().replace(day=17,hour=15))
 def test_numeric_quantity_range_does_not_override_tomorrow(self):
  self.assertEqual(self.due('明天上午九点要完成3-4份报告'),self.anchor().replace(day=17,hour=9))
 def test_short_iso_date_with_clock_remains_supported(self):
  self.assertEqual(self.due('10-17 09:00开会'),self.anchor().replace(day=17,hour=9))
 def test_shared_parser_accepts_full_chinese_date(self):
  with patch.object(util_time,'now',return_value=self.anchor()):
   self.assertEqual(util_time.parse_flexible('2026年11月1日下午三点半'),self.anchor().replace(month=11,day=1,hour=15,minute=30))
 def test_shared_parser_preserves_date_only_midnight(self):
  self.assertEqual(util_time.parse_flexible('2026-11-01'),self.anchor().replace(month=11,day=1,hour=0))
 def test_shared_parser_rejects_invalid_calendar_date(self):
  self.assertIsNone(util_time.parse_flexible('2026年2月30日下午三点'))

class Integration(unittest.TestCase):
 setUp=test_companion.Companion.setUp
 tearDown=test_companion.Companion.tearDown
 def test_interrupted_safe_reply_is_saved_with_status(self):
  self.store.add_message('assistant',OLD)
  def broken():
   yield '这次先把水喝了。'
   raise LLMError('synthetic_disconnect')
  self.llm.stream.return_value=broken()
  events=list(self.agent.chat_stream('接着聊点新的。'))
  done=events[-1]
  self.assertEqual(done['reply_status'],'interrupted')
  self.assertEqual(done['message']['content'],'这次先把水喝了。')
  self.assertTrue(any(e['type']=='notice' and '生成中断' in e['message'] for e in events))
 def test_empty_retry_saves_one_user_and_one_reply(self):
  self.llm.stream.side_effect=[iter([]),iter(['这次收到了。'])]
  events=list(self.agent.chat_stream('继续聊聊吧。'))
  self.assertEqual(events[-1]['reply_status'],'completed')
  self.assertEqual(self.store.count_messages(),2)
  self.assertEqual(events[-1]['message']['content'],'这次收到了。')
 def test_denied_restores_do_not_change_durable_preferences(self):
  language.update_preferences({'questions':'rare','emoji':'off','colloquial':'plain'})
  before=language.preferences()
  for text in ['以后不要恢复自然追问。','以后不要恢复少量表情。','以后不允许自然口语。']:
   self.llm.stream.return_value=iter(['知道了。'])
   list(self.agent.chat_stream(text))
  self.assertEqual(language.preferences(),before)

class Wishes(unittest.TestCase):
 setUp=test_companion.Companion.setUp
 tearDown=test_companion.Companion.tearDown
 def test_only_pending_option_returns_existing_wish(self):
  with patch.object(self_life,'available',return_value=['garden']):
   first=self_life.propose(self.cfg)
   again=self_life.propose(self.cfg)
   self.assertEqual(first['id'],again['id']);self.assertTrue(again['existing'])
   self.assertEqual(len(self_life.wishes()),1)
 def test_only_paused_option_remains_paused(self):
  with patch.object(self_life,'available',return_value=['garden']):
   first=self_life.propose(self.cfg)
   paused=self_life.transition(first['id'],first['version'],'pause')
   again=self_life.propose(self.cfg)
   self.assertEqual(again['version'],paused['version']);self.assertEqual(again['state'],'paused')
 def test_unused_option_preferred_over_existing(self):
  with patch.object(self_life,'available',return_value=['garden','game']):
   first=self_life.propose(self.cfg);second=self_life.propose(self.cfg)
   self.assertEqual((first['kind'],second['kind']),('garden','game'))
 def test_three_wish_limit_still_applies(self):
  with patch.object(self_life,'available',return_value=['garden','game','puzzle','maze']):
   for _ in range(3):self_life.propose(self.cfg)
   with self.assertRaises(ValueError):self_life.propose(self.cfg)

if __name__=='__main__':unittest.main()
