"""新经历层的语境、索引、非破坏性历史与持续创作回归。"""
import json,unittest
from datetime import timedelta
from unittest.mock import patch
from app import experience as exp,pastimes,own_space as space,emotion
from app.util_time import iso,now
from app.proactive import ProactiveEngine
import test_companion

class Experience(unittest.TestCase):
    # 使用隔离的临时聊天库和独立作品空间。
    setUp=test_companion.Companion.setUp
    tearDown=test_companion.Companion.tearDown
    def message(self,text,role='user',at=None):
        item=self.store.add_message(role,text)
        if at:item['created_at']=at
        exp.record(item)
        return item
    def test_mixed_feelings_not_rejection(self):
        data=exp.appraisal('考试通过了，特别开心，但是我也真的好累。')
        self.assertEqual(data['tone'],'mixed');self.assertTrue(data['care']);self.assertTrue(data['joy'])
        state=emotion.EmotionState();original=state.affection
        exp.adapt_emotion(state,'考试通过了但我好累');self.assertGreater(state.concern,0);self.assertEqual(state.affection,original)
    def test_negation_and_quoted_distress(self):
        for text in ('我不累，也不紧张','我没有难过','视频里他说自己好累','如果我难过了会怎样'):
            self.assertFalse(exp.appraisal(text)['care'],text)
        self.assertEqual(exp.appraisal('今天我不开心')['tone'],'care')
        self.assertEqual(exp.appraisal('今天开心不起来')['tone'],'care')
        self.assertEqual(exp.appraisal('考试没有通过了，心里难受')['tone'],'care')
    def test_correction_and_short_response_are_not_hostility(self):
        self.assertEqual(exp.appraisal('你理解错了，我说的是明天')['tone'],'repair')
        for text in ('嗯','好','哦','没事'):
            self.assertEqual(exp.appraisal(text)['tone'],'calm')
    def test_request_space_suspends_proactive_then_return_resumes(self):
        self.message('先别问了，让我静静。');self.assertIsNotNone(exp.quiet_until())
        engine=ProactiveEngine(self.cfg,self.store,self.agent);self.assertEqual(engine.evaluate(),[])
        self.message('我回来啦');self.assertIsNone(exp.quiet_until())
    def test_quiet_request_keeps_explicit_reminders(self):
        self.message('我先忙，让我静静。')
        self.store.add_reminder('喝水',iso(now()+timedelta(minutes=1)))
        engine=ProactiveEngine(self.cfg,self.store,self.agent)
        triggers=engine.evaluate()
        self.assertTrue(triggers);self.assertTrue(all(t['reason']=='reminder' for t in triggers))
    def test_feeling_fades_without_history_deletion(self):
        self.message('考试通过了，但我也真的累',at=iso(now()-timedelta(hours=4)))
        self.assertEqual(exp.feeling()['tone'],'calm')
        conn=exp.database();self.assertEqual(conn.execute("SELECT COUNT(*) FROM events WHERE kind='feeling'").fetchone()[0],1);conn.close()
    def test_plan_and_resolution_keep_source_rows(self):
        plan=self.message('明天我要参加面试，有点紧张')
        self.assertEqual(exp.threads()[0]['message_id'],plan['id'])
        self.message('面试结束了，结果还不错')
        self.assertEqual(exp.threads(),[]);self.assertEqual(exp.threads(True)[0]['state'],'resolved')
        self.assertEqual(self.store.get_message(plan['id'])['content'],plan['content'])
    def test_update_preserves_original_plan(self):
        self.message('明天我要考试')
        self.message('今天我正在准备考试');self.assertEqual(exp.threads()[0]['original_text'],'明天我要考试')
        self.assertEqual(exp.threads()[0]['text'],'今天我正在准备考试')
        conn=exp.database();self.assertEqual(conn.execute("SELECT COUNT(*) FROM events WHERE kind='thread_update'").fetchone()[0],1);conn.close()
    def test_question_negative_quote_not_claimed_complete(self):
        self.message('明天我要参加面试')
        for text in ('面试结束了吗','面试还没有结束了呢','他说面试结束了','明天面试完了再回来'):
            self.message(text);self.assertEqual(exp.threads()[0]['state'],'open',text)
    def test_negated_plan_does_not_become_thread(self):
        self.message('我不打算准备面试了');self.assertEqual(exp.threads(),[])
        self.message('如果我明天要面试，会不会紧张');self.assertEqual(exp.threads(),[])
        self.message('你明天要参加考试吗');self.assertEqual(exp.threads(),[])
    def test_snooze_not_delete_or_fake_completed(self):
        plan=self.message('明天我要考试');thread=exp.threads()[0]
        exp.snooze(thread['id']);self.assertEqual(exp.threads(),[])
        self.assertEqual(exp.threads(True)[0]['state'],'snoozed');self.assertIsNotNone(self.store.get_message(plan['id']))
        self.message('今天还在准备考试');self.assertEqual(exp.threads(),[])
    def test_index_idempotent_and_original_text(self):
        self.message('今天想喝汽水');exp.sync_history(self.store);exp.sync_history(self.store)
        indexed=exp.episodes();self.assertEqual(len(indexed['items'][0]['quotes']),1)
        self.assertEqual(indexed['items'][0]['quotes'][0]['text'],'今天想喝汽水')
        self.assertEqual(self.store.count_messages(),1)
    def test_episode_boundaries_pagination_and_literal_search(self):
        for i in range(35):self.message('聊天100% '+str(i),at=iso(now()+timedelta(minutes=i)))
        first=exp.episodes('100%',limit=2);self.assertTrue(first['has_more'])
        second=exp.episodes('100%',limit=2,before=first['next_before']);self.assertEqual(len(second['items']),1)
        self.assertFalse(set(e['id'] for e in first['items']) & set(e['id'] for e in second['items']))
        self.assertEqual(exp.episodes("%' OR 1=1 --")['items'],[])
    def test_episodes_time_gap(self):
        self.message('晚上聊聊',at=iso(now()-timedelta(hours=5)))
        self.message('我回来啦');self.assertEqual(len(exp.episodes()['items']),2)
    def test_followup_resolved_never_resurfaces(self):
        self.message('明天我要考试',at=iso(now()-timedelta(hours=2)))
        self.assertIn('没有明确结果',exp.followup(self.store))
        self.message('考试考完了');self.assertEqual(exp.followup(self.store),'')
    def test_distress_followup_respects_recovery(self):
        self.message('今天压力好大，有点撑不住')
        self.assertIn('压力好大',exp.followup(self.store))
        self.message('现在好多了，压力小多了');self.assertEqual(exp.followup(self.store),'')
    def test_prompt_keeps_core_and_grounded_quote(self):
        original=self.cfg.section('persona');self.message('我那天喜欢的是苹果汽水')
        messages,_,_=self.agent.build_messages('你还记得上次汽水吗')
        self.assertIn('苹果汽水',messages[0]['content']);self.assertIn('不替换既有人格',messages[0]['content'])
        self.assertEqual(self.cfg.section('persona'),original)
    def test_recall_finds_old_quote_in_rephrased_question(self):
        old=self.message('我那天最喜欢喝苹果汽水')
        for i in range(30):self.message('今天聊天说说天气 '+str(i))
        found=exp.recall_quotes('你还记得之前我说喜欢哪种汽水吗？')
        self.assertTrue(any(q['message_id']==old['id'] for q in found))
        prompt=exp.prompt(self.store,'你还记得之前我说喜欢哪种汽水吗？')
        self.assertIn('苹果汽水',prompt)
    def test_interests_save_versions_and_keep_previous_file(self):
        self.cfg.update({'life':{'creative_activities':True}},persist=False)
        self.llm.complete.side_effect=['第一章：狐狸找到了汽水。','第二章：狐狸把汽水留给朋友。']
        first=pastimes.run(self.cfg,self.store,self.llm,'serial');raw,_=space.read(first['artifact']['kind'],first['artifact']['filename'])
        second=pastimes.run(self.cfg,self.store,self.llm,'serial')
        self.assertEqual(second['step'],2);self.assertNotEqual(first['artifact']['filename'],second['artifact']['filename'])
        self.assertEqual(space.read(first['artifact']['kind'],first['artifact']['filename'])[0],raw)
        self.assertIn('第一章',self.llm.complete.call_args.args[0][1]['content'])
        conn=exp.database();self.assertEqual(conn.execute('SELECT COUNT(*) FROM project_steps').fetchone()[0],2);conn.close()
    def test_sketch_and_logic_are_actual_files(self):
        self.cfg.update({'life':{'creative_activities':True}},persist=False)
        for kind,suffix in (('sketchbook','.svg'),('puzzle','.md')):
            item=pastimes.run(self.cfg,self.store,self.llm,kind)
            data,_=space.read(item['artifact']['kind'],item['artifact']['filename'])
            self.assertTrue(item['artifact']['filename'].endswith(suffix));self.assertGreater(len(data),100)
        self.llm.complete.assert_not_called()
    def test_interests_disabled_and_invalid_fail_cleanly(self):
        for kind in ('serial','bad'):
            with self.assertRaises(ValueError):pastimes.run(self.cfg,self.store,self.llm,kind)
        self.assertEqual(space.listing('activities'),[])
    def test_failed_story_no_project_or_empty_artifact(self):
        self.cfg.update({'life':{'creative_activities':True}},persist=False);self.llm.complete.return_value=''
        with self.assertRaises(ValueError):pastimes.run(self.cfg,self.store,self.llm,'serial')
        self.assertEqual(exp.overview()['projects'],[]);self.assertEqual(space.listing('activities'),[])
    def test_background_reflection_requires_exact_user_evidence(self):
        items=[self.message('我喜欢苹果汽水 '+str(i)) for i in range(6)]
        self.llm.complete.return_value=json.dumps({'quotes':[{'message_id':items[0]['id'],'quote':'我喜欢苹果汽水'},{'message_id':items[1]['id'],'quote':'我已经去了火星'}],'tone':'joy','evidence':{'message_id':items[-1]['id'],'quote':'我喜欢苹果汽水'}})
        reflected=exp.reflect(self.store,self.llm)
        self.assertEqual(len(reflected['quotes']),1);self.assertEqual(reflected['tone'],'joy')
        self.assertEqual(self.store.count_messages(),6);self.assertEqual(self.store.stats()['memories'],0)
        self.assertFalse(exp.reflection_due(self.store))
    def test_reflection_rejects_assistant_or_fabricated_quotes(self):
        for i in range(6):self.message('今天聊一点 '+str(i))
        item=self.message('我有一个虚构故事',role='assistant')
        self.llm.complete.return_value=json.dumps({'quotes':[{'message_id':item['id'],'quote':'我有一个虚构故事'},{'message_id':1,'quote':'假的经历'}]})
        self.assertIsNone(exp.reflect(self.store,self.llm));self.assertFalse(exp.reflection_due(self.store))

if __name__=='__main__':unittest.main()
