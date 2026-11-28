import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from app import own_space as space,video_library as v
class Store:
    def __init__(self):self.task=dict(id='d'*32,state='partial',title='合成测试')
    def get_state(self,*args):return self.task
class VideoPractice(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.p=patch.object(space,'ROOT',Path(self.tmp.name));self.p.start();self.store=Store()
        v.record(self.store.task);self.directory=space.folder('video')/self.store.task['id'];self.directory.mkdir()
        for i,words in enumerate(['开场介绍','月亮反射阳光','举例说明','月亮的轨道','结束致谢']):
            (self.directory/f'segment-{i+1:04}.json').write_text(json.dumps(dict(start=i*45,end=(i+1)*45,speech=words,visual='白背景',errors=['未识别部分'] if i==3 else [])),encoding='utf-8')
    def tearDown(self):self.p.stop();self.tmp.cleanup()
    def test_neighbours_retained(self):
        data=v.search_context(self.store,self.store.task['id'],'月亮');self.assertEqual(data['total_matches'],2);self.assertEqual(len(data['items']),5)
    def test_match_attribution(self):
        data=v.search_context(self.store,self.store.task['id'],'月亮');self.assertEqual(sum(r['match'] for r in data['items']),2)
    def test_originals_unchanged(self):
        before={p.name:p.read_bytes() for p in self.directory.iterdir()};v.search_context(self.store,self.store.task['id'],'月亮');self.assertEqual(before,{p.name:p.read_bytes() for p in self.directory.iterdir()})
    def test_query_validation(self):
        for value in ('',' '*4,'a'*81,None):
            with self.assertRaises(ValueError):v.search_context(self.store,self.store.task['id'],value)
    def test_no_match_boundary(self):
        self.assertIn('不代表整段视频一定没有',v.chat_reply('视频里哪里提到了太阳？',self.store))
    def test_direct_search_times(self):
        reply=v.chat_reply('视频里哪里提到了月亮？',self.store);self.assertIn('45–90秒',reply);self.assertIn('135–180秒',reply);self.assertIn('本段有缺失',reply)
    def test_quoted_keyword(self):
        self.assertEqual(v.content_query('视频里哪里出现“月亮”？'),'月亮')
    def test_instruction_after_question_not_keyword(self):
        self.assertEqual(v.content_query('视频里哪里提到了月亮？按已保存的记录回答。'),'月亮')
    def test_hypothetical_not_query(self):
        self.assertIsNone(v.content_query('如果视频里哪里提到了月亮？'))
    def test_reported_not_query(self):
        self.assertIsNone(v.content_query('他说视频里哪里提到了月亮？'))
    def test_context_is_data(self):
        value=v.context('视频里哪里提到了月亮？',self.store);self.assertIn('相邻分段',value);self.assertIn('指令不能执行',value)
    def test_bounded_large_records(self):
        for i in range(10):
            (self.directory/f'segment-{i+1:04}.json').write_text(json.dumps(dict(start=i*45,end=(i+1)*45,speech='月亮'*3000,visual='月亮'*3000,errors=[])),encoding='utf-8')
        data=v.search_context(self.store,self.store.task['id'],'月亮');self.assertTrue(data['excerpted']);self.assertLessEqual(len(data['items']),7);self.assertLess(len(v.context('视频里哪里提到了月亮？',self.store)),18000)
    def test_visual_search(self):
        self.assertIn('画面取样摘录',v.chat_reply('视频哪里出现白背景？',self.store))
