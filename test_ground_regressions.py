"""Seventh evaluation: memory lifetimes, deliberate topic shifts and video seeking."""
import json,unittest,uuid
from datetime import timedelta
from unittest.mock import patch
import test_companion
from app import memory,dialogue_context as dc,video_library as video,own_space,language
from app.util_time import now,parse_iso

class Lifetimes(unittest.TestCase):
 setUp=test_companion.Companion.setUp
 tearDown=test_companion.Companion.tearDown
 def extract(self,item,text='我今天感冒了。'):
  self.llm.complete.return_value=json.dumps([item],ensure_ascii=False)
  return memory.llm_extract(self.llm,text)
 def item(self,**kwargs):return dict(type='temporary',content='用户今天感冒了。',evidence='我今天感冒了。',**kwargs)
 def test_infinite_hours_do_not_abort_extraction(self):
  items=self.extract(self.item(expires_hours='Infinity'))
  self.assertTrue(items);self.assertIsNotNone(parse_iso(items[0]['expires_at']))
 def test_huge_hours_do_not_abort_batch(self):
  self.llm.complete.return_value=json.dumps([self.item(expires_hours=1e300),dict(type='preference',content='用户喜欢蓝色',evidence='我喜欢蓝色')])
  items=memory.llm_extract(self.llm,'我今天感冒了。我喜欢蓝色。')
  self.assertEqual(len(items),2)
 def test_missing_temporary_expiry_has_lifetime(self):
  self.assertIsNotNone(parse_iso(self.extract(self.item())[0]['expires_at']))
 def test_negative_temporary_expiry_has_lifetime(self):
  self.assertIsNotNone(parse_iso(self.extract(self.item(expires_hours=-4))[0]['expires_at']))
 def test_nan_confidence_does_not_become_certain(self):
  self.assertEqual(self.extract(self.item(confidence='NaN')),[])
 def test_non_string_content_is_not_a_memory(self):
  self.assertEqual(self.extract(dict(type='temporary',content=['用户今天感冒了'],evidence='我今天感冒了。')),[])
 def test_unknown_type_is_normalized_before_expiry(self):
  items=self.extract(dict(type='invalid',content='用户今天感冒了。',evidence='我今天感冒了。'))
  self.assertEqual(items[0]['type'],'fact')
 def test_event_converted_to_plan_gets_expiry(self):
  items=self.extract(dict(type='event',content='用户明天要去图书馆。',evidence='我明天要去图书馆。'),'我明天要去图书馆。')
  self.assertEqual(items[0]['type'],'commitment');self.assertIsNotNone(parse_iso(items[0]['expires_at']))
 def test_delayed_temporary_write_uses_message_clock(self):
  reference=(now()-timedelta(hours=5)).replace(microsecond=0)
  msg=self.store.add_message('user','我今天感冒了。',created_at=reference.isoformat())
  saved=memory.remember(self.store,[self.item()],message_id=msg['id'])
  self.assertEqual(parse_iso(saved[0]['expires_at']),reference+timedelta(hours=72))
 def test_final_planned_write_gets_grounded_deadline(self):
  msg=self.store.add_message('user','我明天上午九点要去图书馆。')
  saved=memory.remember(self.store,[dict(type='event',content='用户明天上午九点要去图书馆',evidence=msg['content'])],message_id=msg['id'])
  self.assertEqual(parse_iso(saved[0]['expires_at']),memory._extract_due_at(msg['content'],parse_iso(msg['created_at']))+timedelta(hours=3))
 def test_explicit_six_hour_temporary_is_retained(self):
  reference=now()
  with patch.object(memory,'now',return_value=reference):items=self.extract(self.item(expires_hours=6))
  self.assertEqual(parse_iso(items[0]['expires_at']),reference.replace(microsecond=0)+timedelta(hours=6))
 def test_bad_hours_dictionary_does_not_abort(self):
  self.assertIsNotNone(parse_iso(self.extract(self.item(expires_hours={'hours':4}))[0]['expires_at']))
 def test_temporary_cannot_use_far_future_due_at(self):
  reference=now().replace(microsecond=0)
  with patch.object(memory,'now',return_value=reference):items=self.extract(self.item(due_at='9999-12-31T23:59:00'))
  self.assertEqual(parse_iso(items[0]['expires_at']),reference+timedelta(hours=72))
 def test_overflowing_commitment_due_at_does_not_abort(self):
  items=self.extract(dict(type='commitment',content='用户约好去图书馆。',evidence='我约好去图书馆。',due_at='9999-12-31T23:59:00'),'我约好去图书馆。')
  self.assertTrue(items);self.assertIsNotNone(parse_iso(items[0]['expires_at']))

class TopicIntent(unittest.TestCase):
 def turn(self,text):return dict(role='user',content=text,source='chat',created_at=now().isoformat())
 def test_dont_switch_is_not_switch(self):self.assertFalse(dc.switched('不要换个话题，我想接着聊。'))
 def test_dont_want_to_switch_is_not_switch(self):self.assertFalse(dc.switched('我不想换个话题。'))
 def test_hypothetical_switch_is_not_switch(self):self.assertFalse(dc.switched('如果我说换个话题，你会怎样？'))
 def test_reported_switch_is_not_switch(self):self.assertFalse(dc.switched('室友说换个话题。'))
 def test_real_switch_after_negated_clause_survives(self):self.assertTrue(dc.switched('不是说要换个话题。不过现在先不聊面试了。'))
 def test_negated_switch_keeps_reference(self):
  turns=[self.turn('我在读银河百科'),self.turn('不要换个话题'),self.turn('那这个呢？')]
  self.assertIn('银河百科',dc.prompt('那这个呢？',turns))
 def test_quoted_switch_never_ends_topic(self):self.assertFalse(dc.switched('“换个话题”是章节标题。'))
 def test_direct_switch_still_works(self):self.assertTrue(dc.switched('我们换个话题吧。'))

class LanguageCalibration(unittest.TestCase):
 setUp=test_companion.Companion.setUp
 tearDown=test_companion.Companion.tearDown
 def test_guard_does_not_override_negated_switch(self):
  self.assertNotIn('他明确换了话题',language.turn_guard('不要换个话题，我想继续。'))
 def test_guard_treats_switch_hypothesis_as_hypothesis(self):
  guard=language.turn_guard('如果我说换个话题，你会怎么理解？')
  self.assertNotIn('他明确换了话题',guard);self.assertIn('假设',guard)
 def test_completed_clarification_checks_actual_last_reply(self):
  guard=language.turn_guard('我不是还没完成，我已经拼完了。',[dict(role='assistant',content='拼完那一下应该挺爽的。',source='chat')])
  self.assertIn('拼完那一下应该挺爽的',guard);self.assertIn('已经与这次澄清一致',guard)
 def test_correcting_a_real_error_still_checks_source(self):
  guard=language.turn_guard('你理解错了，我还没完成。',[dict(role='assistant',content='已经完成啦。',source='chat')])
  self.assertIn('已经完成啦',guard);self.assertIn('确有错误才承认',guard)

class VideoSeeking(unittest.TestCase):
 setUp=test_companion.Companion.setUp
 tearDown=test_companion.Companion.tearDown
 def saved(self):
  job=uuid.uuid4().hex;video.record(dict(id=job,state='completed'))
  self.store.set_state('kele_video_job',dict(id=job,state='completed'))
  directory=own_space.folder('video')/job;directory.mkdir()
  for name,start,end,speech in [('0001',60,90,'第二段是蓝色方块'),('0002',0,45,'第一段是红色圆形'),('0003',3600,3645,'第三段是绿色三角')]:
   (directory/f'segment-{name}.json').write_text(json.dumps(dict(start=start,end=end,speech=speech,visual='',errors=[])),encoding='utf-8')
  return job
 def test_minute_colon_reply(self):
  self.saved();self.assertIn('蓝色方块',video.chat_reply('视频1:05说了什么？',self.store) or '')
 def test_hour_colon_context(self):
  self.saved();self.assertIn('绿色三角',video.context('视频01:00:05说了什么',self.store))
 def test_chinese_minute_word(self):
  self.saved();self.assertIn('蓝色方块',video.chat_reply('视频第1分钟5秒讲了什么',self.store) or '')
 def test_large_plain_seconds_supported(self):
  self.saved();self.assertIn('绿色三角',video.chat_reply('视频第3605秒说了什么',self.store) or '')
 def test_invalid_clock_does_not_map_to_other_segment(self):
  self.saved();self.assertNotIn('蓝色方块',video.chat_reply('视频0:65说了什么',self.store) or '')
 def test_timecode_context_never_executes_quoted_request(self):
  self.saved();self.assertEqual(video.context('他说“视频1:05说了什么”',self.store),'')
 def test_timeline_is_chronological(self):
  job=self.saved();self.assertEqual([s['start'] for s in video.timeline(self.store,job)['items']],[0,60,3600])
 def test_exact_boundary_has_no_previous_segment(self):
  self.saved();reply=video.chat_reply('视频1:30说了什么',self.store) or ''
  self.assertIn('没有保存',reply)
 def test_saved_segment_files_remain_unchanged(self):
  job=self.saved();directory=own_space.folder('video')/job;before={p.name:p.read_bytes() for p in directory.iterdir()}
  video.chat_reply('视频1:05说了什么',self.store);video.context('视频1:05说了什么',self.store)
  self.assertEqual(before,{p.name:p.read_bytes() for p in directory.iterdir()})

if __name__=='__main__':unittest.main()
