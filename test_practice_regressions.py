"""Independent scenarios for attribution, consent, dates and call routing."""
import json,threading,unittest
from unittest.mock import Mock,patch
from app import language as lang,memory,turn_understanding as turn,conversation_flow as flow,emotion
from app import dialogue_context as dc,util_time
import test_companion

class Intent(unittest.TestCase):
 def plan(self,text):return lang.plan(text,pref=lang.DEFAULTS)
 def test_own_feeling_survives_someone_else_quote(self):
  self.assertEqual(self.plan('她说“没什么”，但我有点委屈')['kind'],'care')
 def test_someone_else_bare_feeling_not_own(self):
  self.assertNotEqual(self.plan('她说今天很难过')['kind'],'care')
 def test_quoted_single_curly_style_not_persisted(self):
  self.assertEqual(lang.explicit_preference('‘以后少问问题’只是台词'),{})
 def test_quoted_goodbye_does_not_hide_own_request(self):
  self.assertEqual(self.plan('她说“晚安”，我先去忙了')['kind'],'closure')
 def test_explicit_no_question_for_this_turn(self):
  self.assertFalse(self.plan('这次别问问题，随便陪我聊聊')['allow_question'])
  self.assertEqual(lang.explicit_preference('这次别问问题，随便陪我聊聊'),{})
 def test_quoted_question_is_not_assistant_question_streak(self):
  history=[dict(role='assistant',content='你原话是“你为什么这么说？”我记得。')]
  self.assertEqual(lang.analyze_history(history)['question_streak'],0)
 def test_negated_goodnight_not_farewell(self):
  self.assertNotEqual(self.plan('先别说晚安，我们继续聊')['kind'],'closure')
 def test_bare_reported_correction_not_to_assistant(self):
  self.assertFalse(turn.plan('她说你理解错了')['repair'])
 def test_same_word_in_quote_and_own_statement_keeps_own(self):
  self.assertEqual(self.plan('她说“我很委屈”，我有点委屈')['kind'],'care')
 def test_general_topic_stop_not_retrieved(self):
  text='那件事先不聊了，说点轻松的'
  turns=[dict(role='user',content='我明天考试',created_at=util_time.iso())]
  self.assertEqual(dc.retrieval_query(text,turns),text)
  self.assertIn('已换话题',dc.prompt(text,turns))
 def test_negated_topic_stop_not_switch(self):
  self.assertNotIn('已换话题',dc.prompt('我不是说不聊这个',[]))

class MemoryAttribution(unittest.TestCase):
 setUp=test_companion.Companion.setUp
 tearDown=test_companion.Companion.tearDown
 def test_other_speaker_quote_not_personal_memory(self):
  for text in ('朋友说“我喜欢抹茶”','她说我喜欢抹茶','‘我每天喝咖啡’是一句台词'):
   self.assertEqual(memory.heuristic_extract(text),[],text)
 def test_own_preference_after_quote_kept_with_original_evidence(self):
  text='朋友说“我喜欢抹茶”，但我喜欢乌龙茶'
  items=memory.heuristic_extract(text)
  self.assertTrue(any('乌龙茶' in x['content'] for x in items))
  self.assertFalse(any('抹茶' in x['content'] for x in items))
  self.assertTrue(all(x['evidence'] in text for x in items))
 def test_llm_other_speaker_evidence_rejected(self):
  model=Mock(available=True);model.complete.return_value=json.dumps([dict(type='preference',content='用户喜欢抹茶',evidence='我喜欢抹茶')],ensure_ascii=False)
  self.assertEqual(memory.llm_extract(model,'朋友说“我喜欢抹茶”'),[])
 def test_write_boundary_rechecks_evidence_attribution(self):
  msg=self.store.add_message('user','朋友说“我喜欢抹茶”')
  result=memory.remember(self.store,[dict(type='preference',content='用户喜欢抹茶',evidence='我喜欢抹茶')],message_id=msg['id'])
  self.assertEqual(result,[])
  self.assertEqual(self.store.get_message(msg['id'])['content'],msg['content'])
 def test_hypothesis_never_saved(self):
  self.assertEqual(memory.heuristic_extract('假如我喜欢抹茶会怎样'),[])

 def test_quoted_object_does_not_leave_incomplete_fact(self):
  items=memory.heuristic_extract('我最喜欢“红色”')
  self.assertEqual(len(items),1);self.assertEqual(items[0]['evidence'],'我最喜欢“红色”')
  self.assertIn('红色',items[0]['content'])

class EmotionalAttribution(unittest.TestCase):
 def test_friend_bare_words_do_not_become_rejection(self):
  self.assertNotEqual(emotion.detect_event('朋友说你很烦',hour=12)[0],'cold')
 def test_own_affection_after_report_survives(self):
  self.assertEqual(emotion.detect_event('朋友说你很烦，但我喜欢你',hour=12)[0],'praise')
 def test_own_response_to_speaking_style_is_still_own(self):
  self.assertEqual(emotion.detect_event('他说话方式让我难过',hour=12)[0],'sad')

class Dates(unittest.TestCase):
 def test_invalid_iso_returns_none(self):
  for s in ('2026-02-30 12:00','2026-99-12 25:00','2026-10-16 99:99'):
   self.assertIsNone(util_time.parse_iso(s),s)
 def test_half_hour_out_of_range_returns_none(self):
  for s in ('25点半','99点半','明天25点半'):
   self.assertIsNone(util_time.parse_flexible(s),s)
 def test_half_hour_valid(self):
  value=util_time.parse_flexible('明天20点半');self.assertEqual((value.hour,value.minute),(20,30))
 def test_month_day_uses_current_year(self):
  moment=util_time.now();value=util_time.parse_flexible(moment.strftime('%m-%d')+' 23:59');self.assertEqual(value.year,moment.year)

class VisualRouting(unittest.TestCase):
 def test_quote_does_not_trigger_camera_analysis(self):
  self.assertFalse(flow.needs_call_vision('她说“看看我”，这句台词是什么意思'))
 def test_do_not_look_is_not_visual_request(self):
  self.assertFalse(flow.needs_call_vision('不用看我，我们继续聊'))
 def test_positive_request_after_negative_is_retained(self):
  self.assertTrue(flow.needs_call_vision('先别看衣服，帮我看看手里是什么'))
 def test_pre_cancelled_call_does_not_touch_provider(self):
  cancel=threading.Event();cancel.set();llm=Mock();cfg=Mock()
  with patch('app.conversation_flow.vision.stream_reply') as observer:
   events=list(flow.stream_reply(llm,cfg,[dict(role='user',content='看看我')],b'image','call',cancel))
   self.assertEqual(events,[]);observer.assert_not_called();llm.stream.assert_not_called()

class MediaFidelity(unittest.TestCase):
 def wave(self,samples):
  import array,io,wave
  out=io.BytesIO()
  with wave.open(out,'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(array.array('h',samples).tobytes())
  return out.getvalue()
 def samples(self,wav):
  import array,io,wave
  with wave.open(io.BytesIO(wav)) as w:return array.array('h',w.readframes(w.getnframes()))
 def test_outer_silence_reduced_but_quiet_voice_preserved(self):
  from app.video_understanding import trim_edge_silence
  voice=[50,-50]*8000;original=self.wave([0]*32000+voice+[0]*160000)
  result=trim_edge_silence(original);samples=self.samples(result)
  self.assertLess(len(result),len(original));self.assertEqual(list(samples[8000:24000]),voice)
 def test_interior_pause_not_removed(self):
  from app.video_understanding import trim_edge_silence
  interior=[120,-120]*4000+[0]*32000+[120,-120]*4000
  wav=self.wave(interior);self.assertEqual(trim_edge_silence(wav),wav)
 def test_streamed_wav_placeholder_size_rebuilt_from_actual_audio(self):
  import struct
  from app.video_understanding import trim_edge_silence
  original=bytearray(self.wave([100,-100]*8000+[0]*32000))
  struct.pack_into('<I',original,4,0xffffffff);struct.pack_into('<I',original,40,0xffffffff)
  result=trim_edge_silence(bytes(original))
  self.assertEqual(len(self.samples(result)),24000)
  self.assertEqual(struct.unpack_from('<I',result,4)[0],len(result)-8)
 def test_single_frame_short_video_not_falsely_three_frames(self):
  from app import video_understanding as v
  with patch.object(v,'check'),patch.object(v,'tools',return_value=('ffmpeg','ffprobe')),patch.object(v,'run',return_value=b'\xff\xd8test') as decode,patch.object(v,'describe_frames',return_value='一个红色圆形'):
   result=v.analyze_visual('test.mp4',Mock(),0,.3)
  self.assertEqual(decode.call_count,1);self.assertEqual(result[-1],1)
