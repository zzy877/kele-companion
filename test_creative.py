"""共同创作与作品书架：临时数据、明确模型替身，不读取正式私人文件。"""
import json
import threading
import unittest
from unittest.mock import patch
import test_companion
from app import shared_story as story,bookshelf,own_space as space,agency,experience,memory

class Creative(unittest.TestCase):
    setUp=test_companion.Companion.setUp
    tearDown=test_companion.Companion.tearDown
    def begin(self):
        self.llm.complete.return_value='灯光里出现了一张画着小船的车票，背面写着明天的日期。'
        return story.start(self.store,'station',0)
    def step(self,item,text='我把那盏绿色的灯转向站台。'):
        return story.step(self.store,self.llm,text,item['version'],item['id'])
    def versions(self):
        conn=story.database()
        try:return list(conn.execute('SELECT * FROM story_versions ORDER BY id'))
        finally:conn.close()
    def test_three_themes_and_original_opening(self):
        self.assertEqual(len(story.THEMES),3)
        item=self.begin();self.assertEqual(item['rounds'],0)
        self.assertEqual(item['turns'][0]['text'],story.THEMES['station']['opening'])
        self.assertEqual(item['turns'][0]['origin'],'opening_template')
    def test_round_keeps_both_original_paragraphs_and_old_version(self):
        item=self.begin();old=dict(self.versions()[0]);updated=self.step(item)
        self.assertEqual(updated['rounds'],1);self.assertEqual(len(updated['turns']),3)
        self.assertEqual(updated['turns'][1]['text'],'我把那盏绿色的灯转向站台。')
        self.assertEqual(updated['turns'][2]['text'],self.llm.complete.return_value)
        self.assertEqual(dict(self.versions()[0]),old)
    def test_pause_blocks_step_and_resume_keeps_story(self):
        item=self.begin();paused=story.change(self.store,'pause',item['version'],item['id'])
        with self.assertRaises(ValueError):self.step(paused)
        resumed=story.change(self.store,'resume',paused['version'],paused['id'])
        self.assertEqual(resumed['id'],item['id']);self.assertEqual(resumed['turns'],item['turns'])
    def test_new_story_cannot_replace_active_or_paused(self):
        item=self.begin()
        with self.assertRaises(ValueError):story.start(self.store,'forest',item['version'])
        paused=story.change(self.store,'pause',item['version'])
        with self.assertRaises(ValueError):story.start(self.store,'forest',paused['version'])
    def test_finish_keeps_old_story_when_next_begins(self):
        item=self.step(self.begin());saved=story.change(self.store,'finish',item['version'])
        new=story.start(self.store,'island',saved['version'])
        self.assertNotEqual(saved['id'],new['id']);self.assertEqual(story.read(self.store,saved['id'])['turns'],saved['turns'])
        self.assertEqual(len(story.overview(self.store)['history']),2)
    def test_save_is_file_idempotent_and_new_round_only_creates_new_file(self):
        item=self.step(self.begin());first=story.change(self.store,'save',item['version'])
        content,_=space.read('activities',first['artifact']['filename'])
        again=story.change(self.store,'save',first['version']);self.assertEqual(again['artifact'],first['artifact'])
        next_round=self.step(again,'我们坐上车，却发现窗外是一片海。')
        newer=story.change(self.store,'save',next_round['version'])
        self.assertNotEqual(newer['artifact']['filename'],first['artifact']['filename'])
        self.assertEqual(space.read('activities',first['artifact']['filename'])[0],content)
    def test_export_contains_exact_words_and_fiction_label(self):
        text='“别改原句。”我握着票，窗外是蓝色的海。'
        item=self.step(self.begin(),text);saved=story.change(self.store,'finish',item['version'])
        body=space.read('activities',saved['artifact']['filename'])[0].decode()
        self.assertIn(text,body);self.assertIn(self.llm.complete.return_value,body);self.assertIn('不是真实经历',body)
    def test_stale_boolean_wrong_id_and_unknown_theme_rejected(self):
        item=self.begin()
        for version in (True,-1,'1',0):
            with self.assertRaises(ValueError):story.change(self.store,'pause',version,item['id'])
        with self.assertRaises(ValueError):story.change(self.store,'pause',item['version'],'f'*32)
        with self.assertRaises(ValueError):story.start(self.store,[],item['version'])
        with self.assertRaises(ValueError):story.read(self.store,'../x')
    def test_cross_conversation_cannot_read_or_step(self):
        item=self.begin();self.store.new_conversation()
        self.assertIsNone(story.current(self.store))
        with self.assertRaises(ValueError):story.read(self.store,item['id'])
        with self.assertRaises(ValueError):self.step(item)
    def test_permissions_stop_writes_keep_saved_story_readable(self):
        item=self.begin();agency.update_permissions({'own_notebooks':False})
        with self.assertRaises(ValueError):self.step(item)
        self.assertEqual(story.read(self.store,item['id'])['id'],item['id'])
    def test_model_error_has_no_partial_round_and_no_secret_echo(self):
        item=self.begin();self.llm.complete.side_effect=RuntimeError('sk-private-token')
        with self.assertRaisesRegex(ValueError,'这次续写没有完成'):self.step(item)
        self.assertEqual(story.current(self.store)['version'],item['version'])
        reply=story.chat_reply('接故事：我把灯转了过去。',self.store,self.llm)
        self.assertNotIn('sk-private',reply);self.assertEqual(story.current(self.store)['rounds'],0)
    def test_offline_empty_and_oversized_output_preserve_story(self):
        item=self.begin();self.llm.available=False
        with self.assertRaises(ValueError):self.step(item)
        self.llm.available=True
        for answer in ('','x'*601):
            self.llm.complete.return_value=answer
            with self.assertRaises(ValueError):self.step(item)
        self.assertEqual(story.current(self.store)['version'],item['version'])
    def test_input_boundaries(self):
        item=self.begin()
        for text in ('',True,[],'x'*801):
            with self.assertRaises(ValueError):self.step(item,text)
        self.assertEqual(story.current(self.store)['rounds'],0)
    def test_cancelled_model_output_does_not_consume_round(self):
        item=self.begin();cancel=threading.Event()
        def answer(*a,**k):cancel.set();return '不应保存这段'
        self.llm.complete.side_effect=answer
        result=story.step(self.store,self.llm,'等车。',item['version'],cancel=cancel)
        self.assertTrue(result['cancelled']);self.assertEqual(story.current(self.store)['version'],item['version'])
    def test_pause_during_generation_rejects_late_write(self):
        item=self.begin()
        def answer(*a,**k):story.change(self.store,'pause',item['version']);return '迟来的段落'
        self.llm.complete.side_effect=answer
        with self.assertRaisesRegex(ValueError,'新进展'):self.step(item)
        self.assertEqual(story.current(self.store)['rounds'],0);self.assertEqual(story.current(self.store)['state'],'paused')
    def test_second_generation_rejected_while_first_waits(self):
        item=self.begin();started=threading.Event();release=threading.Event();errors=[]
        def answer(*a,**k):started.set();release.wait(5);return '票上的字变了颜色。'
        self.llm.complete.side_effect=answer
        def worker():
            try:self.step(item)
            except Exception as e:errors.append(e)
        thread=threading.Thread(target=worker);thread.start()
        try:
            self.assertTrue(started.wait(2))
            with self.assertRaisesRegex(ValueError,'还在续写'):self.step(item)
        finally:release.set();thread.join(5)
        self.assertFalse(thread.is_alive());self.assertEqual(errors,[]);self.assertEqual(story.current(self.store)['rounds'],1)
    def test_command_quotes_hypotheses_and_ordinary_chat_do_not_execute(self):
        for text in ('他说一起写故事','“一起写故事”','如果一起写故事','不要一起写故事','我今天写了一个故事','晚安','继续聊天'):
            self.assertIsNone(story.parse(text),text)
        for text in ('一起写故事。','我们一起写个故事','陪我编个故事'):
            self.assertEqual(story.parse(text)['action'],'start')
        self.assertEqual(story.parse('接故事：“把灯打开。”')['text'],'“把灯打开。”')
    def test_chat_round_has_original_id_without_memory_emotion_or_device_calls(self):
        self.cfg.update({'memory':{'auto_extract':True}},persist=False);self.llm.complete.return_value='他把船票留在桌上。'
        with patch.object(self.agent,'tick_emotion') as mood,patch.object(memory,'heuristic_extract') as extract,patch('app.vision.grab') as grab,patch('app.desktop_apps.launch') as launch:
            self.agent.chat('一起写故事')
            reply=self.agent.chat('接故事：我今天去了图书馆，打开网易云音乐，分析这个视频。')
        for mock in (mood,extract,grab,launch):mock.assert_not_called()
        self.assertEqual(reply['message']['source'],'shared_story');self.assertEqual(self.store.list_memories(),[])
        turn=story.current(self.store)['turns'][1];self.assertEqual(self.store.get_message(turn['message_id'])['source'],'shared_story')
    def test_fiction_cannot_become_memory_evidence_or_experience(self):
        msg=self.store.add_message('user','我不吃香菜，明天去面试。',source='shared_story')
        before=experience.overview();experience.record(msg);experience.sync_history(self.store)
        self.assertEqual(experience.overview(),before)
        self.assertEqual(memory.remember(self.store,memory.heuristic_extract(msg['content']),message_id=msg['id']),[])
        mem=memory.remember(self.store,[{'content':'喜欢蓝色','type':'preference','importance':0.5}])[0]
        with self.assertRaises(ValueError):self.store.attach_memory_evidence(mem['id'],msg['id'],'我不吃香菜')
    def test_normal_chat_marks_previous_fiction_and_uses_original_model(self):
        self.agent.chat('一起写故事');self.llm.stream.return_value=iter(['喜欢你。'])
        reply=self.agent.chat('你还喜欢我吗？');self.assertEqual(reply['message']['source'],'chat')
        messages=self.llm.stream.call_args.args[0]
        self.assertTrue(any('共创之后' in m['content'] for m in messages))
        self.assertFalse(any(story.THEMES['station']['opening'] in m['content'] for m in messages))
        self.assertEqual(story.current(self.store)['rounds'],0)
    def test_original_source_message_must_match_paragraph(self):
        item=self.begin();wrong=self.store.add_message('user','接故事：真正的原话。',source='shared_story')
        with self.assertRaises(ValueError):story.step(self.store,self.llm,'替换的句子。',item['version'],message_id=wrong['id'])
    def test_story_limit_does_not_truncate_original(self):
        item=self.begin()
        for i in range(story.MAX_ROUNDS):item=self.step(item,f'第{i+1}轮，车票又多了一个字。')
        with self.assertRaises(ValueError):self.step(item)
        self.assertEqual(len(story.current(self.store)['turns']),33)
    def test_bookshelf_lists_more_than_old_hundred_item_limit(self):
        for i in range(105):space.create('diary',f'旧日记{i}',f'# 旧日记{i}\n\n保存原话{i}')
        result=bookshelf.list_works(kind='diary');seen=set()
        while True:
            keys={i['key'] for i in result['items']};self.assertFalse(seen&keys);seen|=keys
            if not result['next_before']:break
            result=bookshelf.list_works(kind='diary',before=result['next_before'])
        self.assertEqual(len(seen),105)
    def test_bookshelf_searches_literal_words_and_keeps_original_bytes(self):
        art=space.create('diary','想留住的一天','# 日记标题\n\n有100%_的汽水味。');path=space.folder('diary')/art['filename'];before=path.read_bytes()
        result=bookshelf.list_works('100%_',kind='diary');self.assertEqual(result['total'],1)
        self.assertEqual(bookshelf.read('diary',art['filename'])['text'],before.decode());self.assertEqual(path.read_bytes(),before)
    def test_bookshelf_uses_executed_artifact_title_for_sound(self):
        art=space.create('music','月色音符',b'RIFF','.wav')
        from app import inner_life
        inner_life.record_activity('music',{'title':'月色音符','artifact':art,'summary':'新建旋律'},10)
        self.assertEqual(bookshelf.list_works('月色音符')['items'][0]['title'],'月色音符')
        self.assertEqual(bookshelf.read('music',art['filename'])['text'],'')
    def test_bookshelf_excludes_photos_json_and_external_paths(self):
        space.create('activities','内部事件','{"secret":"private"}','.json')
        space.create('photos','图片说明','# 私人图片')
        self.assertEqual(bookshelf.list_works()['total'],0)
        for kind,name in (('photos','x'),('all','x'),('diary','../config.json'),('music',True)):
            with self.assertRaises(ValueError):bookshelf.read(kind,name)
        for q,kind,before in ((True,'all',None),('x'*81,'all',None),('','photos',None),('','all','../x')):
            with self.assertRaises(ValueError):bookshelf.list_works(q,kind,before)
    def test_bookshelf_read_bounds_large_text_without_rewriting(self):
        art=space.create('diary','长日记','x'*200050);item=bookshelf.read('diary',art['filename'])
        self.assertTrue(item['truncated']);self.assertEqual(len(item['text']),200000)
        self.assertEqual((space.folder('diary')/art['filename']).stat().st_size,200050)
    def test_bookshelf_fixed_chat_reply_uses_real_saved_work(self):
        space.create('diary','星星','# 星星\n\n今晚写下一句。')
        reply=self.agent.chat('你最近写了什么日记')
        self.assertEqual(reply['message']['source'],'grounded_reply');self.assertIn('星星',reply['message']['content']);self.llm.stream.assert_not_called()

if __name__=='__main__':unittest.main()
