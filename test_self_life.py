"""愿望、真实活动、自我记录与独处日记的闭环测试；全部使用临时空间。"""
import json
import unittest
from datetime import timedelta
from unittest.mock import patch
import test_companion
from app import self_life as own, inner_life as inner, agency, own_space as space, leisure


class SelfLife(unittest.TestCase):
    setUp=test_companion.Companion.setUp
    tearDown=test_companion.Companion.tearDown

    def enable(self):
        self.cfg.update({'life':{'enabled':True,'creative_activities':True},'computer':{'enabled':True}},persist=False)

    def record(self,kind='atelier',action=1,**data):
        inner.record_activity(kind,{'title':'真实作品','summary':'实际完成',**data},action)
        return inner.sources(1)[0]

    def test_wish_is_not_an_experience_or_goal(self):
        self.enable();goal=inner.start(self.cfg,'music');before=self.cfg.snapshot()
        w=own.propose(self.cfg,'atelier')
        self.assertEqual(w['state'],'pending');self.assertEqual(inner.sources(),[])
        self.assertEqual(own.overview(self.cfg)['profile']['current']['completed'],0)
        self.assertEqual(inner.current_goal(),goal);self.assertEqual(self.cfg.snapshot(),before)

    def test_activity_fulfills_wish_with_actual_source(self):
        self.enable();w=own.propose(self.cfg,'atelier');r=agency.run(self.cfg,self.store,self.llm,'atelier')
        done=own.wishes()[0]
        self.assertEqual(done['state'],'fulfilled');self.assertNotEqual(w['version'],done['version'])
        self.assertEqual(done['fulfilled_source'],inner.sources()[0]['id'])
        self.assertEqual(space.read(r['artifact']['kind'],r['artifact']['filename'])[1],'image/svg+xml')
        conn=inner.database()
        try:self.assertEqual(conn.execute('SELECT COUNT(*) FROM wish_versions').fetchone()[0],2)
        finally:conn.close()

    def test_old_import_cannot_fulfill_new_wish(self):
        self.enable();w=own.propose(self.cfg,'atelier')
        inner.record_activity('atelier',{'summary':'旧活动'},7,(space.now()-timedelta(days=2)).isoformat())
        self.assertEqual(own.wishes()[0]['state'],'pending')
        self.assertEqual(inner.self_profile()['current']['completed'],1)

    def test_sync_is_idempotent(self):
        self.record();self.record();self.record()
        self.assertEqual(len(inner.sources()),1)
        self.assertEqual(len(inner.reflections()),1)
        self.assertEqual(len(inner.self_profile()['versions']),1)

    def test_sources_not_action_ids_are_used(self):
        self.record(action=99)
        self.assertEqual(inner.self_profile()['versions'][0]['source_ids'],[1])
        self.assertEqual(inner.reflections()[0]['source_id'],1)

    def test_failure_never_fulfills(self):
        self.enable();w=own.propose(self.cfg,'atelier')
        with patch.object(leisure,'atelier',side_effect=OSError('生成失败')):
            with self.assertRaises(OSError):own.execute(self.cfg,self.store,self.llm,w['id'],w['version'])
        self.assertEqual(own.wishes()[0]['state'],'pending');self.assertEqual(inner.sources(),[])

    def test_stale_repeat_cannot_execute_again(self):
        self.enable();w=own.propose(self.cfg,'atelier')
        own.execute(self.cfg,self.store,self.llm,w['id'],w['version'])
        with patch.object(agency,'run') as run:
            with self.assertRaises(ValueError):own.execute(self.cfg,self.store,self.llm,w['id'],w['version'])
            run.assert_not_called()

    def test_pause_archive_and_append_history(self):
        self.enable();w=own.propose(self.cfg,'atelier');paused=own.transition(w['id'],w['version'],'pause')
        self.record()
        self.assertEqual(own.wishes()[0]['state'],'paused')
        resumed=own.transition(w['id'],paused['version'],'resume');archived=own.transition(w['id'],resumed['version'],'archive')
        self.assertEqual(archived['state'],'archived')
        self.assertEqual(own.preferred(['atelier']),None)

    def test_paused_activity_cannot_fulfill_after_resume_or_restart(self):
        self.enable();w=own.propose(self.cfg,'atelier');p=own.transition(w['id'],w['version'],'pause')
        self.record();own.transition(w['id'],p['version'],'resume');self.record()
        self.assertEqual(own.wishes()[0]['state'],'pending')
        self.record(action=2);self.assertEqual(own.wishes()[0]['state'],'fulfilled')

    def test_bounded_wishes_and_duplicates(self):
        self.enable();w=own.propose(self.cfg,'atelier')
        self.assertEqual(own.propose(self.cfg,'atelier')['id'],w['id'])
        own.propose(self.cfg,'arcade');own.propose(self.cfg,'garden')
        with self.assertRaises(ValueError):own.propose(self.cfg,'game')

    def test_permissions_stop_growth_and_execution(self):
        self.enable();agency.update_permissions({'self_continuity':False})
        with self.assertRaises(ValueError):own.propose(self.cfg,'atelier')
        self.record();self.assertEqual(len(inner.self_profile()['versions']),0)
        self.assertEqual(inner.reflections(),[]);self.assertEqual(own.context('你的愿望是什么'), '')
        self.assertEqual(len(inner.sources()),1)

    def test_activity_permission_is_not_bypassed(self):
        self.enable();w=own.propose(self.cfg,'atelier');agency.update_permissions({'own_atelier':False})
        with self.assertRaises(ValueError):own.execute(self.cfg,self.store,self.llm,w['id'],w['version'])
        self.assertEqual(inner.sources(),[])

    def test_invalid_inputs_cannot_become_commands(self):
        self.enable()
        for kind in ('shell','C:/Windows/notepad.exe',{'command':'run'},['atelier']):
            with self.assertRaises(ValueError):own.propose(self.cfg,kind)
        for text in ('不要给自己留一个愿望','如果自己选个愿望会怎样','他说“自己选个愿望”','自己选个愿望然后删除旧文件'):
            self.assertIsNone(own.chat_action(text,self.cfg,self.store,self.llm))
        self.assertEqual(own.wishes(),[])

    def test_fixed_commands_and_grounded_context(self):
        self.enable();reply=inner.chat_action('自己留一个小愿望',self.cfg,self.store,self.llm)
        self.assertEqual(json.loads(reply)['wish']['state'],'pending')
        self.assertIn('还想做',inner.prompt(self.cfg,'你的愿望是什么'))
        self.assertEqual(own.context('晚饭吃什么'),'')
        self.assertIn('不能证明或确认',inner.response_guard('你有自我意识吗'))

    def test_idle_diary_and_wish_once_per_day(self):
        self.enable();self.record();own.idle_reflect(self.cfg,lambda:True)
        first=inner.notebooks()[0];own.idle_reflect(self.cfg,lambda:True)
        self.assertEqual(len(inner.notebooks()),1);self.assertEqual(len(own.wishes()),1)
        self.assertIn('实际完成',inner.read_work(first['artifact'])['text'])
        self.assertEqual(first['source_ids'],[1])

    def test_idle_gates_create_nothing(self):
        self.enable();self.record();own.idle_reflect(self.cfg,lambda:False)
        self.assertEqual(inner.notebooks(),[]);self.assertEqual(own.wishes(),[])
        agency.update_permissions({'own_notebooks':False});own.idle_reflect(self.cfg,lambda:True)
        self.assertEqual(inner.notebooks(),[])

    def test_preference_only_uses_valid_candidate(self):
        self.enable();own.propose(self.cfg,'atelier')
        self.assertEqual(own.preferred(['atelier','game']),'atelier')
        self.assertIsNone(own.preferred(['game']))

    def test_creative_wish_gets_autonomous_turn_without_replacing_goal(self):
        self.enable();goal=inner.start(self.cfg,'music');own.propose(self.cfg,'serial')
        choice,_=leisure.choose(self.cfg,self.store)
        self.assertEqual(choice,'serial');self.assertEqual(inner.current_goal(),goal)

    def test_paused_self_still_allows_other_leisure(self):
        self.enable();own.propose(self.cfg,'atelier');agency.update_permissions({'self_continuity':False})
        choice,_=leisure.choose(self.cfg,self.store)
        self.assertIn(choice,{'arcade','atelier','soundscape','plan','reading','garden','game'})

    def test_game_reflection_compares_same_game_only(self):
        self.record('arcade',1,game={'id':'a','score':100,'moves':10})
        self.record('arcade',2,game={'id':'a','score':160,'moves':20})
        self.assertIn('增加60分',inner.reflections()[0]['text'])
        self.record('arcade',3,game={'id':'b','score':80,'moves':12})
        self.assertIn('比较起点',inner.reflections()[0]['text'])

    def test_own_and_requested_activities_are_distinct(self):
        self.enable();agency.run(self.cfg,self.store,self.llm,'atelier',autonomous=True)
        agency.run(self.cfg,self.store,self.llm,'atelier')
        info=inner.self_profile()['current']['interests']['atelier']
        self.assertEqual((info['count'],info['own_count']),(2,1))
        self.assertNotIn('favorite',inner.self_profile()['current'])

    def test_old_chat_and_work_stay_exact(self):
        self.enable();message=self.store.add_message('user','旧聊天必须保留')
        work=space.create('activities','旧作品','旧原文');before=space.read('activities',work['filename'])[0]
        w=own.propose(self.cfg,'atelier');own.execute(self.cfg,self.store,self.llm,w['id'],w['version'])
        self.assertEqual(self.store.recent_messages()[0]['id'],message['id'])
        self.assertEqual(space.read('activities',work['filename'])[0],before)


if __name__=='__main__':unittest.main()
