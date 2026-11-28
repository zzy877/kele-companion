import json,tempfile,unittest,uuid
from pathlib import Path
from unittest.mock import Mock,patch
from app import video_understanding as v, video_library as library,own_space as space
from app.db import Store
class VideoTraining(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.patch=patch.object(space,'ROOT',Path(self.tmp.name)/'own');self.patch.start();self.addCleanup(self.patch.stop)
  self.store=Store(Path(self.tmp.name)/'qa.db',wal=False);self.addCleanup(self.store.close_all)
  self.cfg=Mock();v._CANCEL.clear();self.addCleanup(v._CANCEL.clear)
 def parts(self,n=25):return [dict(start=i*45,end=(i+1)*45,speech='片段'+str(i)+'的对白'*900,visual='画面'*900,errors=[]) for i in range(n)]
 def test_failed_group_uses_excerpts_and_final_continues(self):
  llm=Mock();llm.complete.side_effect=[RuntimeError('secret provider URL'), '中段摘要','尾段摘要','最终总结']
  summary,ok,failed=v.summarize(llm,self.cfg,'视频',{},self.parts())
  self.assertEqual((summary,ok,failed),('最终总结',True,1));self.assertEqual(llm.complete.call_count,4)
  data=json.loads(llm.complete.call_args.args[0][-1]['content']);self.assertTrue(data['chronological_summaries'][0]['summary_unavailable'])
  self.assertIn('片段24',llm.complete.call_args_list[-2].args[0][-1]['content']);self.assertNotIn('secret',str(data))
 def test_total_summary_failure_keeps_readable_result(self):
  llm=Mock();llm.complete.side_effect=RuntimeError('unavailable')
  summary,ok,failed=v.summarize(llm,self.cfg,'视频',{},self.parts(2))
  self.assertFalse(ok);self.assertIn('2段',summary);self.assertEqual(failed,0)
 def test_truncated_short_clip_is_explicitly_excerpted(self):
  llm=Mock();llm.complete.return_value='内容摘要'
  v.summarize(llm,self.cfg,'视频',{},self.parts(2))
  data=json.loads(llm.complete.call_args.args[0][-1]['content']);self.assertTrue(data['chronological_summaries'][0]['excerpted'])
 def test_request_sizes_are_bounded_for_two_hour_video(self):
  llm=Mock();llm.complete.return_value='简短总结'
  v.summarize(llm,self.cfg,'视频',{},self.parts(160))
  self.assertLess(max(len(c.args[0][-1]['content']) for c in llm.complete.call_args_list),15000)
  self.assertEqual(llm.complete.call_count,15)
 def test_all_failed_groups_still_have_bounded_final_request(self):
  llm=Mock();llm.complete.side_effect=RuntimeError('down')
  summary,ok,failed=v.summarize(llm,self.cfg,'视频',{},self.parts(160))
  self.assertFalse(ok);self.assertEqual(failed,14)
  self.assertLess(len(llm.complete.call_args.args[0][-1]['content']),22000)
 def test_cancel_never_becomes_fallback_completion(self):
  llm=Mock();llm.complete.side_effect=v.Cancelled()
  with self.assertRaises(v.Cancelled):v.summarize(llm,self.cfg,'视频',{},self.parts(2))
 def saved(self):
  job=uuid.uuid4().hex;library.record(dict(id=job,state='completed'));d=space.folder('video')/job;d.mkdir()
  for i in range(12):(d/f'segment-{i+1:04}.json').write_text(json.dumps(dict(start=i*45,end=(i+1)*45,speech='红色圆形' if i%2 else '蓝色方块',visual='书桌',errors=[])),encoding='utf-8')
  return job
 def test_search_paginates_matches_without_writing(self):
  job=self.saved();before=library.segments(self.store,job);r=library.timeline(self.store,job,query='红色')
  self.assertEqual(r['total'],6);self.assertEqual(r['all_segments'],12);self.assertEqual(r['items'][0]['start'],45)
  self.assertEqual(library.segments(self.store,job),before)
 def test_visual_search_and_zero_results(self):
  job=self.saved();r=library.timeline(self.store,job,query='书桌');self.assertEqual(r['next_offset'],8)
  self.assertEqual(len(library.timeline(self.store,job,offset=8,query='书桌')['items']),4)
  self.assertEqual(library.timeline(self.store,job,query='不存在')['items'],[])
 def test_search_does_not_execute_query(self):
  job=self.saved();self.assertEqual(library.timeline(self.store,job,query='<script>删除</script>')['items'],[])
  with self.assertRaises(ValueError):library.timeline(self.store,job,query='字'*81)
