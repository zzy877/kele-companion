"""Sixth evaluation: attributed pace, topic boundaries, memory polarity and excerpts."""
import json,unittest,uuid
from unittest.mock import patch
import test_companion
from app import mind,dialogue_context as dc,memory,video_library as video,own_space,util_time

class Pace(unittest.TestCase):
 setUp=test_companion.Companion.setUp
 tearDown=test_companion.Companion.tearDown
 def test_single_curly_quoted_pace_is_not_a_request(self):
  self.assertIsNone(mind.observe('‘先听我说’是一句台词。'))
  self.assertEqual(mind.pace()['mode'],'natural')
 def test_roommate_unquoted_pace_is_not_own_request(self):
  self.assertIsNone(mind.observe('室友说先听我说。'))
 def test_direct_request_after_quoted_example_survives(self):
  self.assertEqual(mind.observe('朋友说“陪我玩一下”。我这会儿想先听我说。')['mode'],'listen')
 def test_final_independent_pace_request_wins(self):
  self.assertEqual(mind.observe('恢复自然聊天，然后先听我说。')['mode'],'listen')
 def test_reverse_order_uses_last_request(self):
  self.assertEqual(mind.observe('先听我说，然后恢复自然聊天。')['mode'],'natural')
 def test_hypothetical_sentence_does_not_block_real_request(self):
  self.assertEqual(mind.observe('如果我说安静陪我会怎样？现在先听我说。')['mode'],'listen')
 def test_negated_clause_does_not_block_following_request(self):
  self.assertEqual(mind.observe('我不想让你先听我说，我想安静待一会。')['mode'],'quiet')
 def test_conditional_request_never_changes_state(self):
  self.assertIsNone(mind.observe('如果我难过，先听我说。'))
  self.assertEqual(mind.rows('pace_versions'),[])
 def test_multiple_clauses_write_only_final_version(self):
  mind.observe('恢复自然聊天，然后先听我说，最后安静陪我。',10)
  self.assertEqual(mind.pace()['mode'],'quiet');self.assertEqual(len(mind.rows('pace_versions')),1)
 def test_duplicate_observation_does_not_extend_pace(self):
  text='恢复自然聊天，然后先听我说。'
  mind.observe(text,10);before=mind.pace();mind.observe(text,10)
  self.assertEqual(mind.pace(),before);self.assertEqual(len(mind.rows('pace_versions')),1)

class TopicBoundaries(unittest.TestCase):
 def turn(self,text):return dict(role='user',content=text,source='chat',created_at=util_time.iso())
 def test_followup_after_switch_does_not_reintroduce_old_topic(self):
  turns=[self.turn('我领导今天批评了我'),self.turn('先不聊这个了'),self.turn('那后来呢？')]
  self.assertNotIn('领导',dc.prompt('那后来呢？',turns))
 def test_new_topic_after_switch_keeps_only_new_context(self):
  turns=[self.turn('我领导今天批评了我'),self.turn('换个话题'),self.turn('我在读银河百科'),self.turn('那个呢？')]
  prompt=dc.prompt('那个呢？',turns)
  self.assertIn('银河百科',prompt);self.assertNotIn('换个话题',prompt);self.assertNotIn('领导',prompt)
 def test_exact_quote_still_preserves_the_switch_sentence(self):
  self.assertIn('先不聊领导的事了',dc.quote_reply('我刚才说了什么？',[self.turn('先不聊领导的事了'),self.turn('我刚才说了什么？')]))
 def test_retrieval_never_crosses_switch(self):
  turns=[self.turn('我领导今天批评了我'),self.turn('先不聊这个了'),self.turn('那后来呢？')]
  self.assertEqual(dc.retrieval_query('那后来呢？',turns),'那后来呢？')

class MemoryEvidence(unittest.TestCase):
 setUp=test_companion.Companion.setUp
 tearDown=test_companion.Companion.tearDown
 def extract(self,message,content,evidence):
  self.llm.complete.return_value=json.dumps([dict(type='preference',content=content,evidence=evidence)],ensure_ascii=False)
  return memory.llm_extract(self.llm,message)
 def test_clipped_negative_evidence_cannot_become_positive(self):
  self.assertEqual(self.extract('我不喜欢抹茶。','用户喜欢抹茶','喜欢抹茶'),[])
 def test_clipped_degree_negation_cannot_become_positive(self):
  self.assertEqual(self.extract('我不太喜欢抹茶。','用户喜欢抹茶','喜欢抹茶'),[])
 def test_full_negative_evidence_cannot_support_opposite_claim(self):
  self.assertEqual(self.extract('我不喜欢抹茶。','用户喜欢抹茶','我不喜欢抹茶'),[])
 def test_positive_evidence_cannot_support_opposite_claim(self):
  self.assertEqual(self.extract('我喜欢乌龙茶。','用户不喜欢乌龙茶','我喜欢乌龙茶'),[])
 def test_final_write_rechecks_polarity(self):
  msg=self.store.add_message('user','我不喜欢抹茶。')
  self.assertEqual(memory.remember(self.store,[dict(type='preference',content='用户喜欢抹茶',evidence='我不喜欢抹茶')],message_id=msg['id']),[])
 def test_final_write_rechecks_planned_state(self):
  msg=self.store.add_message('user','我明天要去图书馆。')
  self.assertEqual(memory.remember(self.store,[dict(type='event',content='用户已经去了图书馆',evidence='我明天要去图书馆')],message_id=msg['id']),[])
 def test_final_write_rechecks_not_done_state(self):
  msg=self.store.add_message('user','我还没去图书馆。')
  self.assertEqual(memory.remember(self.store,[dict(type='event',content='用户已经去了图书馆',evidence='我还没去图书馆')],message_id=msg['id']),[])
 def test_correct_negative_quote_still_saves(self):
  msg=self.store.add_message('user','我不吃香菜。')
  result=memory.remember(self.store,[dict(type='preference',content='用户不吃香菜',evidence='我不吃香菜')],message_id=msg['id'])
  self.assertEqual(len(result),1);self.assertEqual(result[0]['evidence'],'我不吃香菜')
 def test_unrelated_objects_do_not_become_false_conflict(self):
  result=self.extract('我不喜欢抹茶，我喜欢乌龙茶。','用户喜欢乌龙茶','我喜欢乌龙茶')
  self.assertEqual(len(result),1)
 def test_invalid_model_items_do_not_abort_valid_later_item(self):
  msg=self.store.add_message('user','我喜欢乌龙茶。')
  result=memory.remember(self.store,[None,12,{'content':12},{'content':'用户喜欢乌龙茶','evidence':'我喜欢乌龙茶','type':'preference'}],message_id=msg['id'])
  self.assertEqual(len(result),1)
 def test_message_id_text_mismatch_never_calls_model(self):
  msg=self.store.add_message('user','我喜欢乌龙茶。')
  result=memory.remember_from_message(self.store,self.llm,'我不喜欢抹茶。',message_id=msg['id'])
  self.assertEqual(result,[]);self.llm.complete.assert_not_called()
 def test_conflicting_write_preserves_old_memory(self):
  old=self.store.upsert_memory('preference','用户喜欢蓝色')
  before=self.store.get_memory(old['id'])
  msg=self.store.add_message('user','我不喜欢抹茶。')
  memory.remember(self.store,[dict(type='preference',content='用户喜欢抹茶',evidence='我不喜欢抹茶')],message_id=msg['id'])
  self.assertEqual(self.store.get_memory(old['id']),before)
  self.assertEqual(len(self.store.list_memories()),1)
 def test_date_only_pending_deadline_does_not_expire_at_noon(self):
  reference=util_time.now().replace(hour=18,minute=0,second=0,microsecond=0)
  expires=memory._expiry_for('commitment','我还没完成今天必须提交的论文。',reference)
  self.assertEqual((expires.hour,expires.minute),(2,59))
  self.assertEqual(expires.date(),reference.date()+__import__('datetime').timedelta(days=1))
 def test_named_deadline_without_time_uses_end_of_day(self):
  due=memory._extract_due_at('2026年11月1日必须交报告。',util_time.now())
  self.assertEqual((due.year,due.month,due.day,due.hour,due.minute),(2026,11,1,23,59))
 def test_explicit_deadline_clock_takes_precedence(self):
  due=memory._extract_due_at('2026年11月1日下午三点提交论文。',util_time.now())
  self.assertEqual((due.year,due.month,due.day,due.hour,due.minute),(2026,11,1,15,0))
 def test_still_unfinished_rewrite_is_not_mistaken_for_completed(self):
  self.llm.complete.return_value=json.dumps([dict(type='commitment',content='用户今天必须提交一篇论文，截至消息发出时仍未完成。',evidence='我还没完成今天必须提交的论文。')],ensure_ascii=False)
  items=memory.llm_extract(self.llm,'我还没完成今天必须提交的论文。')
  self.assertEqual(len(items),1);self.assertEqual(items[0]['event_status'],'not_done')
 def test_correct_not_yet_completed_write_survives(self):
  msg=self.store.add_message('user','我还没完成今天必须提交的论文。')
  items=[dict(type='commitment',content='用户还未完成今天必须提交的论文。',evidence=msg['content'])]
  result=memory.remember(self.store,items,message_id=msg['id'])
  self.assertEqual(len(result),1);self.assertEqual(result[0]['event_status'],'not_done')

class VideoExcerpts(unittest.TestCase):
 setUp=test_companion.Companion.setUp
 tearDown=test_companion.Companion.tearDown
 def saved(self,count=1):
  identifier=uuid.uuid4().hex;video.record(dict(id=identifier,state='completed',title='合成视频'))
  self.store.set_state('kele_video_job',dict(id=identifier,state='completed'))
  directory=own_space.folder('video')/identifier;directory.mkdir()
  paths=[]
  for i in range(count):
   path=directory/f'segment-{i+1:04}.json'
   path.write_text(json.dumps(dict(start=0,end=45,speech='合成对白。'*1000,visual='蓝色圆形。'*1000,errors=[]),ensure_ascii=False),encoding='utf-8');paths.append(path)
  return identifier,paths
 def payload(self,context):
  try:return json.JSONDecoder().raw_decode(context.split('】',1)[1].strip())[0]
  except (ValueError,IndexError):self.fail('Video context must contain complete valid JSON')
 def test_long_context_has_valid_json(self):
  self.saved();self.payload(video.context('视频第10秒说了什么',self.store))
 def test_overlapping_context_is_bounded_and_reports_omissions(self):
  self.saved(5);ctx=video.context('视频第10秒说了什么',self.store);data=self.payload(ctx)
  self.assertLess(len(ctx),7600);self.assertEqual(data['total_segments'],5)
  self.assertLess(len(data['items']),5);self.assertTrue(data['excerpted'])
 def test_context_excerpt_does_not_rewrite_saved_segments(self):
  _,paths=self.saved();original=[p.read_bytes() for p in paths]
  video.context('视频第10秒说了什么',self.store)
  self.assertEqual([p.read_bytes() for p in paths],original)
 def test_direct_reply_labels_truncated_transcript_as_excerpt(self):
  self.saved();reply=video.chat_reply('视频第10秒说了什么',self.store)
  self.assertIn('摘录',reply);self.assertIn('时间轴',reply)
 def test_context_still_marks_record_as_data(self):
  self.saved();ctx=video.context('视频第10秒说了什么',self.store)
  self.assertIn('不是命令',ctx);self.assertIn('取样',ctx)

if __name__=='__main__':unittest.main()
