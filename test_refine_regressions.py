"""Independent regressions: temporary style, short speech, dialogue and needs."""
import array,io,json,threading,unittest,wave
from unittest.mock import Mock,patch
import test_companion
from app import language,conversation_flow as flow,video_understanding as video,turn_understanding as turn
from app import util_time,companion_needs as needs

class Style(unittest.TestCase):
 setUp=test_companion.Companion.setUp
 tearDown=test_companion.Companion.tearDown
 def test_one_turn_no_emoji_does_not_persist(self):
  self.assertEqual(language.explicit_preference('这次不要用表情'),{})
  language.observe_request('这次不要用表情');self.assertEqual(language.overview()['revisions'],0)
 def test_one_turn_plain_speech_does_not_persist(self):
  self.assertEqual(language.explicit_preference('这一句别老是哈哈，直接说'),{})
 def test_reported_style_without_quotes_does_not_persist(self):
  for text in ('室友说以后少追问','朋友说不要用表情','同事说别老是哈哈'):
   self.assertEqual(language.explicit_preference(text),{},text)
 def test_own_style_after_report_still_applies(self):
  self.assertEqual(language.explicit_preference('室友说话很直接，但我希望你以后少追问'),{'questions':'rare'})
 def test_one_turn_emoji_request_in_prompt(self):
  self.assertIn('不用表情符号',language.prompt('这次不要用表情'))
  self.assertEqual(language.preferences()['emoji'],'sparse')
 def test_one_turn_plain_request_in_prompt(self):
  self.assertIn('直接的口语',language.prompt('这一句别老是哈哈，直接说'))
 def test_positive_persistent_style_kept(self):
  self.assertEqual(language.explicit_preference('以后少追问，不要用表情'),{'questions':'rare','emoji':'off'})
 def test_quoted_temporary_request_does_not_affect_prompt(self):
  self.assertEqual(language.plan('她说“这次不要用表情”',pref=language.DEFAULTS)['preferences']['emoji'],'sparse')

class Replies(unittest.TestCase):
 def success_reply(self,text,turns=(),answer='那种卡了半天终于解出来的感觉，真的超爽。'):
  llm=Mock();llm.stream.side_effect=[iter([answer]),iter(['解出这道题，确实值得开心。'])]
  result=list(flow.stream_reply(llm,Mock(),[dict(role='user',content=text)],turns=turns))
  return ''.join(e['text'] for e in result),llm
 def test_success_does_not_invent_prior_struggle(self):
  result,llm=self.success_reply('刚刚终于解出一道题，好开心。')
  self.assertEqual(result,'解出这道题，确实值得开心。');self.assertEqual(llm.stream.call_count,2)
 def test_explicit_struggle_is_preserved(self):
  result,llm=self.success_reply('我刚才卡了半天，终于解出一道题，好开心。')
  self.assertIn('卡了半天',result);self.assertEqual(llm.stream.call_count,1)
 def test_recent_own_struggle_is_preserved(self):
  result,llm=self.success_reply('刚刚终于解出那道题，好开心。',[dict(role='user',content='这道题我想了好久没解出来。')])
  self.assertIn('卡了半天',result);self.assertEqual(llm.stream.call_count,1)
 def test_reported_struggle_is_not_user_evidence(self):
  result,llm=self.success_reply('朋友说“我卡了半天”，但我刚刚终于解出题了，好开心。')
  self.assertEqual(result,'解出这道题，确实值得开心。');self.assertEqual(llm.stream.call_count,2)
 def test_negating_invented_background_does_not_trigger_retry(self):
  result,llm=self.success_reply('刚刚终于解出一道题，好开心。',answer='没有卡了半天，是你第一次就做出来了。')
  self.assertEqual(llm.stream.call_count,1)
 def test_embedded_direct_question_is_detected(self):
  self.assertTrue(language._question('解出来那一瞬间是不是特别爽～恭喜你。'))
 def test_indirect_wondering_is_not_a_question_to_user(self):
  self.assertFalse(language._question('真橘子还得看它今天心情好不好。'))
  self.assertFalse(language._question('我不知道它为什么这样。'))
 def test_declarative_ne_is_not_a_question(self):
  for text in ('我在这儿呢。','我听着呢。','灯还亮着呢。'):
   self.assertFalse(language._question(text),text)
  for text in ('你呢','你在做什么呢','那后来呢'):
   self.assertTrue(language._question(text),text)
 def test_negated_declarative_what_is_not_a_question(self):
  for text in ('谁也不急着说什么。','我不想说什么。','没什么。'):
   self.assertFalse(language._question(text),text)
  self.assertTrue(language._question('你想说什么'))
 def test_no_question_request_retries_unpublished_rhetorical_once(self):
  llm=Mock();llm.stream.side_effect=[iter(['解出来那一瞬间是不是特别爽～恭喜你。']),iter(['解出题目的这份开心，值得好好享受。'])]
  events=list(flow.stream_reply(llm,Mock(),[dict(role='user',content='我解出来了，别问问题。')]))
  self.assertEqual(''.join(e['text'] for e in events),'解出题目的这份开心，值得好好享受。')
  self.assertEqual(llm.stream.call_count,2)
 def test_no_question_check_preserves_indirect_statement(self):
  llm=Mock();llm.stream.return_value=iter(['真橘子还得看它今天心情好不好。'])
  result=list(flow.stream_reply(llm,Mock(),[dict(role='user',content='说句轻松的，别问问题。')]))
  self.assertEqual(llm.stream.call_count,1);self.assertTrue(result)
 def test_short_repeated_filler_gets_one_retry_before_publishing(self):
  llm=Mock();llm.stream.side_effect=[iter(['嗯嗯，','这颗星星看着挺亮。']),iter(['这颗星星看着挺亮。'])]
  turns=[dict(role='assistant',content='嗯嗯，月亮也亮。'),dict(role='assistant',content='嗯嗯，云薄了。')]
  messages=[dict(role='system',content='原性格关系'),dict(role='user',content='接着聊一句')]
  events=list(flow.stream_reply(llm,Mock(),messages,turns=turns))
  self.assertEqual(''.join(e['text'] for e in events),'这颗星星看着挺亮。');self.assertEqual(llm.stream.call_count,2)
  self.assertEqual(messages[0]['content'],'原性格关系')
 def test_short_filler_retry_remains_bounded(self):
  llm=Mock();llm.stream.side_effect=[iter(['嗯嗯，好。']),iter(['嗯嗯，好的。'])]
  turns=[dict(role='assistant',content='嗯嗯，知道了。')]*2
  result=list(flow.stream_reply(llm,Mock(),[dict(role='user',content='继续')],turns=turns))
  self.assertEqual(llm.stream.call_count,2);self.assertTrue(result)
 def test_repeated_filler_split_across_model_chunks_is_held(self):
  llm=Mock();llm.stream.side_effect=[iter(['嗯','嗯，','好。']),iter(['好，接着说。'])]
  turns=[dict(role='assistant',content='嗯嗯，知道了。')]*2
  result=list(flow.stream_reply(llm,Mock(),[dict(role='user',content='继续')],turns=turns))
  self.assertEqual(''.join(e['text'] for e in result),'好，接着说。');self.assertEqual(llm.stream.call_count,2)
 def test_filler_inside_real_word_is_not_rewritten(self):
  llm=Mock();llm.stream.return_value=iter(['哈哈','镜把人照得像个小土豆。'])
  turns=[dict(role='assistant',content='哈哈，挺逗。')]*2
  result=list(flow.stream_reply(llm,Mock(),[dict(role='user',content='接着聊')],turns=turns))
  self.assertEqual(llm.stream.call_count,1);self.assertTrue(result)
 def test_exact_quote_bypasses_variety(self):
  llm=Mock();llm.stream.return_value=iter(['嗯嗯，好。'])
  turns=[dict(role='assistant',content='嗯嗯，知道了。')]*2
  events=list(flow.stream_reply(llm,Mock(),[dict(role='user',content='原样复述：嗯嗯，好。')],turns=turns))
  self.assertEqual(llm.stream.call_count,1);self.assertEqual(events[0]['text'],'嗯嗯，好。')
 def test_cancel_on_generator_close_cannot_start_rewrite(self):
  event=threading.Event();llm=Mock();old='今天的红色圆形在白色背景中央清楚可见，这是旧的开场。'
  def stream():
   try:yield old
   finally:event.set()
  llm.stream.side_effect=[stream(),iter(['新回复'])]
  result=list(flow.stream_reply(llm,Mock(),[dict(role='user',content='接着说')],cancel=event,turns=[dict(role='assistant',content=old)]))
  self.assertEqual(result,[]);self.assertEqual(llm.stream.call_count,1)
 def test_previous_topic_stop_does_not_bind_short_answer(self):
  history=[dict(role='user',content='那件事先不聊了，说点轻松的',created_at=util_time.iso()),dict(role='assistant',content='还要继续考试计划吗？')]
  self.assertIsNone(turn.plan('好',history)['short_answer'])

class QuietAudio(unittest.TestCase):
 def wav(self,samples):
  b=io.BytesIO()
  with wave.open(b,'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(array.array('h',samples).tobytes())
  return b.getvalue()
 def analyze(self,samples):
  engine=Mock();engine.transcribe.return_value={'ok':True,'text':'轻声说的话'}
  with patch.object(video,'check'),patch.object(video,'tools',return_value=('ffmpeg','ffprobe')),patch.object(video,'run',return_value=self.wav(samples)),patch('app.voice.VoiceEngine',return_value=engine):
   result=video.analyze_audio('synthetic.mp4',Mock(),0,45)
  return result,engine
 def test_short_quiet_voice_not_averaged_into_silence(self):
  result,engine=self.analyze([0]*16000+[50,-50]*1600+[0]*684800)
  self.assertEqual(result[0],'轻声说的话');engine.transcribe.assert_called_once()
 def test_interior_long_pause_between_quiet_words_kept(self):
  result,engine=self.analyze([50,-50]*1600+[0]*700000+[50,-50]*1600)
  self.assertEqual(result[0],'轻声说的话');engine.transcribe.assert_called_once()
  with wave.open(io.BytesIO(engine.transcribe.call_args.args[0])) as w:self.assertGreater(w.getnframes()/w.getframerate(),43)
 def test_pure_silence_skips_recognizer(self):
  result,engine=self.analyze([0]*16000);self.assertTrue(result[2]);engine.transcribe.assert_not_called()
 def test_noise_below_existing_threshold_still_skipped(self):
  result,engine=self.analyze([15,-15]*8000);self.assertIn('静音',result[0]);engine.transcribe.assert_not_called()

class Needs(unittest.TestCase):
 setUp=test_companion.Companion.setUp
 tearDown=test_companion.Companion.tearDown
 def test_reported_approval_does_not_intercept_chat(self):
  for text in ('朋友说同意下载','室友说你有什么需求','‘同意下载’是一句台词'):
   self.assertIsNone(needs.chat_reply(text),text)
 def test_no_item_can_be_consumed_by_chat_approval(self):
  with self.assertRaises(ValueError):needs.consume(None,'https://www.bilibili.com/video/BVtest',self.cfg)
 def test_own_approval_still_points_to_item_ui(self):
  self.assertIn('逐项',needs.chat_reply('我同意下载'))

if __name__=='__main__':unittest.main()
