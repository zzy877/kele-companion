"""Fourth-round scenario bank: evidence scope, exact recall and robust timelines."""
import json,unittest,uuid
from unittest.mock import Mock,patch
import test_companion
from app import memory,dialogue_context as dc,reply_references as refs,inner_life as inner
from app import video_library as library,video_understanding as video,own_space as space,util_time

class MixedMemory(unittest.TestCase):
 setUp=test_companion.Companion.setUp
 tearDown=test_companion.Companion.tearDown
 def test_fact_before_question_survives(self):
  items=memory.heuristic_extract('我喜欢乌龙茶。你喜欢什么？')
  self.assertEqual([i['evidence'] for i in items],['我喜欢乌龙茶'])
 def test_fact_after_question_survives(self):
  items=memory.heuristic_extract('你喜欢什么？我不吃香菜。')
  self.assertEqual([i['evidence'] for i in items],['我不吃香菜'])
 def test_fact_and_independent_request_are_separated(self):
  self.assertEqual([i['evidence'] for i in memory.heuristic_extract('我喜欢蓝色，帮我推荐一本书')],['我喜欢蓝色'])
 def test_hypothetical_branch_never_becomes_fact(self):
  self.assertEqual(memory.heuristic_extract('如果我搬家，我住在北京。'),[])
 def test_new_sentence_after_hypothesis_can_be_fact(self):
  items=memory.heuristic_extract('如果我搬家会怎样？我喜欢乌龙茶。')
  self.assertEqual([i['evidence'] for i in items],['我喜欢乌龙茶'])
 def test_other_speakers_hypothesis_does_not_block_own_fact(self):
  items=memory.heuristic_extract('朋友说“如果我喜欢抹茶”。我喜欢乌龙茶。')
  self.assertEqual([i['evidence'] for i in items],['我喜欢乌龙茶'])
 def test_llm_mixed_message_still_extracts_verified_own_fact(self):
  self.llm.complete.return_value=json.dumps([dict(type='preference',content='用户喜欢乌龙茶',evidence='我喜欢乌龙茶')],ensure_ascii=False)
  result=memory.llm_extract(self.llm,'我喜欢乌龙茶。你喜欢什么？')
  self.assertEqual(len(result),1);self.llm.complete.assert_called_once()
 def test_llm_hypothesis_consequence_cannot_slip_through(self):
  self.llm.complete.return_value=json.dumps([dict(type='profile',content='用户住在北京',evidence='我住在北京')],ensure_ascii=False)
  self.assertEqual(memory.llm_extract(self.llm,'如果我搬家，我住在北京。'),[])
 def test_final_write_rejects_conditional_fact(self):
  msg=self.store.add_message('user','如果我搬家，我住在北京。')
  result=memory.remember(self.store,[dict(type='profile',content='我住在北京',evidence='我住在北京')],message_id=msg['id'])
  self.assertEqual(result,[])
 def test_question_substring_does_not_become_evidence_in_mixed_message(self):
  self.llm.complete.return_value=json.dumps([dict(type='preference',content='用户喜欢抹茶',evidence='我喜欢抹茶'),dict(type='preference',content='用户喜欢乌龙茶',evidence='我喜欢乌龙茶')],ensure_ascii=False)
  items=memory.llm_extract(self.llm,'你还记得我喜欢抹茶吗？我喜欢乌龙茶。')
  self.assertEqual([i['evidence'] for i in items],['我喜欢乌龙茶'])
 def test_final_write_rejects_partial_evidence_from_question(self):
  msg=self.store.add_message('user','你还记得我喜欢抹茶吗？我喜欢乌龙茶。')
  result=memory.remember(self.store,[dict(type='preference',content='用户喜欢抹茶',evidence='我喜欢抹茶')],message_id=msg['id'])
  self.assertEqual(result,[])
 def test_partial_translation_request_does_not_become_evidence(self):
  msg=self.store.add_message('user','帮我翻译我喜欢抹茶。我喜欢乌龙茶。')
  result=memory.remember(self.store,[dict(type='preference',content='用户喜欢抹茶',evidence='我喜欢抹茶')],message_id=msg['id'])
  self.assertEqual(result,[])
 def test_condition_about_someone_else_still_governs_consequence(self):
  self.assertEqual(memory.heuristic_extract('如果朋友说我喜欢抹茶，我住在北京。'),[])
 def test_newline_ends_hypothetical_scope(self):
  items=memory.heuristic_extract('如果我搬家，我住在北京\n我喜欢乌龙茶。')
  self.assertEqual([i['evidence'] for i in items],['我喜欢乌龙茶'])
 def test_model_receives_only_independent_fact_clauses(self):
  self.llm.complete.return_value='[]'
  memory.llm_extract(self.llm,'帮我翻译我喜欢抹茶。我喜欢乌龙茶。')
  payload=self.llm.complete.call_args.kwargs['messages'][-1]['content']
  self.assertIn('我喜欢乌龙茶',payload);self.assertNotIn('翻译',payload);self.assertNotIn('抹茶',payload)

class NaturalTimes(unittest.TestCase):
 def anchor(self):
  from datetime import datetime,timezone,timedelta
  return datetime(2026,10,16,17,0,tzinfo=timezone(timedelta(hours=8)))
 def test_chinese_afternoon_expiry_from_original_time(self):
  due=memory._extract_due_at('明天下午三点要去面试',self.anchor())
  self.assertEqual((due.day,due.hour,due.minute),(17,15,0))
  expires=memory._expiry_for('commitment','明天下午三点要去面试',self.anchor())
  self.assertEqual(expires.hour,18)
 def test_chinese_quarter_and_half_hour(self):
  with patch.object(util_time,'now',return_value=self.anchor()):
   for text,h,m in [('明天下午两点半',14,30),('明天上午九点一刻',9,15),('明天晚上八点三刻',20,45)]:
    value=util_time.parse_flexible(text);self.assertIsNotNone(value,text);self.assertEqual((value.day,value.hour,value.minute),(17,h,m))
 def test_midnight_is_end_of_named_evening(self):
  due=memory._extract_due_at('明天晚上十二点有安排',self.anchor())
  self.assertEqual((due.day,due.hour),(18,0))
  with patch.object(util_time,'now',return_value=self.anchor()):
   self.assertEqual(util_time.parse_flexible('明天晚上十二点'),due)
 def test_invalid_explicit_clock_not_misread(self):
  for text in ('明天25点开会','明天下午二十五点开会','明天10点99分开会'):
   self.assertIsNone(memory._extract_due_at(text,self.anchor()),text)
 def test_chinese_minutes_and_noon(self):
  due=memory._extract_due_at('明天中午十二点三十五分有会议',self.anchor())
  self.assertEqual((due.hour,due.minute),(12,35))
 def test_arabic_clock_stays_supported(self):
  due=memory._extract_due_at('明天下午3点半开会',self.anchor())
  self.assertEqual((due.day,due.hour,due.minute),(17,15,30))

class ExactRecall(unittest.TestCase):
 def turn(self,text):return dict(role='user',content=text,created_at=util_time.iso())
 def test_long_last_words_not_silently_truncated(self):
  text='我想保留的原文'+('蓝色汽水。'*150)+'这是原文结尾'
  reply=dc.quote_reply('我刚才说了什么？',[self.turn(text),self.turn('我刚才说了什么？')])
  self.assertIn(text,reply)
 def test_long_explicit_reference_not_silently_truncated(self):
  text=('完整引用资料。'*300)+'不能漏掉的结尾'
  reply=refs.quote_reply('这句话说了什么？',dict(role='user',content=text,source='chat'))
  self.assertIn(text,reply)
 def test_long_fiction_reference_keeps_source_label(self):
  text=('虚构小岛。'*400)+'虚构结尾'
  reply=refs.quote_reply('引用的话说了什么？',dict(role='assistant',content=text,source='shared_story'))
  self.assertIn(text,reply);self.assertIn('虚构故事台词',reply)
 def test_regular_continuity_stays_bounded(self):
  turns=[self.turn('我'+('自己的原话'*300))]
  self.assertLessEqual(len(dc.previous_users('那后来呢',turns)[0]['content']),500)
 def test_other_speaker_exact_recall_request_not_intercepted(self):
  self.assertIsNone(dc.quote_reply('朋友说“我刚才说了什么？”',[self.turn('珍贵原文')]))

class Reflection(unittest.TestCase):
 def records(self):
  return [dict(id=i,kind='activity',created_at=util_time.iso(),data={'title':'活动'+str(i),'summary':'很长的实际记录。'*1500}) for i in range(1,11)]
 def test_reflection_payload_is_valid_json_with_long_evidence(self):
  llm=Mock(available=True);llm.complete.return_value='{}'
  inner.reflect_choice(self.records(),llm)
  data=json.loads(llm.complete.call_args.args[0][1]['content'])
  self.assertLessEqual(len(data['记录']),8)
  self.assertTrue(all(r['id'] in range(1,11) for r in data['记录']))
 def test_model_cannot_pick_unseen_evidence_id(self):
  llm=Mock(available=True);llm.complete.return_value=json.dumps(dict(source_id=10,feeling='satisfied',next='wander'))
  result=inner.reflect_choice(self.records(),llm)
  self.assertEqual(result['origin'],'local_reflection');self.assertEqual(result['source_id'],1)
 def test_visible_choice_is_preserved(self):
  llm=Mock(available=True);llm.complete.return_value=json.dumps(dict(source_id=2,feeling='quiet',next='wander'))
  result=inner.reflect_choice(self.records(),llm)
  self.assertEqual(result['origin'],'model_reflection');self.assertEqual(result['source_id'],2)
 def test_untrusted_extra_fields_do_not_become_actions(self):
  llm=Mock(available=True);llm.complete.return_value=json.dumps(dict(source_id=2,feeling='quiet',next='wander',command='erase'))
  self.assertEqual(inner.reflect_choice(self.records(),llm)['origin'],'local_reflection')

class Timeline(unittest.TestCase):
 setUp=test_companion.Companion.setUp
 tearDown=test_companion.Companion.tearDown
 def segment(self,**patches):
  identifier=uuid.uuid4().hex
  library.record(dict(id=identifier,state='completed',title='合成视频'))
  self.store.set_state('kele_video_job',dict(id=identifier,state='completed'))
  directory=space.folder('video')/identifier;directory.mkdir()
  row=dict(start=0,end=45,speech='测试对白',visual='红色圆形',errors=[]);row.update(patches)
  path=directory/'segment-0001.json';path.write_text(json.dumps(row,ensure_ascii=False),encoding='utf-8')
  return identifier,path
 def test_null_errors_do_not_hide_valid_segment(self):
  identifier,path=self.segment(errors=None);before=path.read_bytes()
  rows=library.segments(self.store,identifier)
  self.assertEqual(len(rows),1);self.assertEqual(rows[0]['speech'],'测试对白');self.assertEqual(rows[0]['errors'],[])
  self.assertEqual(before,path.read_bytes())
 def test_string_error_is_one_message_not_individual_characters(self):
  identifier,_=self.segment(errors='语音服务未完成')
  self.assertEqual(library.segments(self.store,identifier)[0]['errors'],['语音服务未完成'])
 def test_null_speech_and_visual_never_become_literal_none(self):
  identifier,_=self.segment(speech=None,visual=None)
  row=library.segments(self.store,identifier)[0]
  self.assertEqual((row['speech'],row['visual']),('',''))
 def test_nontext_speech_is_not_presented_as_dialogue(self):
  identifier,_=self.segment(speech={'text':'猜测内容'})
  self.assertEqual(library.segments(self.store,identifier)[0]['speech'],'')
 def test_quoted_video_timestamp_does_not_pull_old_context(self):
  self.segment();self.assertEqual(library.context('朋友说“视频第10秒有对白”，这是台词。',self.store),'')
 def test_own_timestamp_question_still_gets_evidence(self):
  self.segment();self.assertIn('测试对白',library.context('视频第10秒说了什么',self.store))
 def test_reported_video_command_is_not_executed(self):
  self.assertIsNone(video.intent('室友说分析这个视频'))
 def test_single_curly_quoted_command_is_not_executed(self):
  self.assertIsNone(video.intent('‘分析这个视频’是一句台词'))
 def test_own_video_command_after_report_survives(self):
  self.assertEqual(video.intent('室友说先休息，我想分析这个视频'),'start')
 def test_invalid_segment_range_stays_rejected(self):
  identifier,_=self.segment(start=45,end=20);self.assertEqual(library.segments(self.store,identifier),[])

if __name__=='__main__':unittest.main()
