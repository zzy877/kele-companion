"""个人生活与有限自主执行回归；只用临时数据库、作品和模拟模型。"""
import hashlib
import json
import sqlite3
from datetime import timedelta
from unittest.mock import patch
import unittest
import test_companion
from app import inner_life as inner, agency, own_space as space


class InnerLife(unittest.TestCase):
    setUp = test_companion.Companion.setUp
    tearDown = test_companion.Companion.tearDown

    def enable(self):
        self.cfg.update({'life': {'creative_activities': True, 'enabled': True}, 'computer': {'enabled': True}}, persist=False)
        self.llm.complete.return_value = '{"kind":"puzzles"}'

    def test_full_goal_creates_collection_and_retains_originals(self):
        self.enable()
        old = space.create('activities', '旧作品', '永远保留的旧原文')
        before = hashlib.sha256(space.read('activities', old['filename'])[0]).hexdigest()
        message = self.store.add_message('user', '珍贵的原聊天')
        cfg = self.cfg.snapshot()
        goal = inner.start(self.cfg, 'puzzles')
        for _ in range(4):
            done = inner.advance(self.cfg, self.store, self.llm, goal['id'], goal['version'])
            goal = done['goal']
        self.assertEqual(goal['state'], 'completed')
        self.assertEqual(len(goal['results']), 4)
        self.assertIsNone(inner.current_goal())
        collection = inner.read_work(done['artifact'])
        self.assertIn('原文选段', collection['text'])
        self.assertEqual(before, hashlib.sha256(space.read('activities', old['filename'])[0]).hexdigest())
        self.assertEqual(self.store.recent_messages()[0]['id'], message['id'])
        self.assertEqual(self.cfg.snapshot(), cfg)
        conn = inner.database()
        try:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM goal_versions').fetchone()[0], 9)
        finally:conn.close()

    def test_invalid_model_choice_cannot_execute_commands(self):
        self.enable()
        for text in ('{"kind":"shell","command":"erase"}', '{"kind":"puzzles","path":"C:/notes.txt"}', 'not json'):
            self.llm.complete.return_value = text
            kind, origin = inner.choose(self.cfg, self.llm)
            self.assertIn(kind, inner.available(self.cfg))
            self.assertEqual(origin, 'local_choice')

    def test_valid_model_choice_is_distinguished_from_user_choice(self):
        self.enable()
        goal = inner.start(self.cfg, llm=self.llm)
        self.assertEqual(goal['kind'], 'puzzles')
        self.assertEqual(goal['origin'], 'model_choice')
        self.assertEqual(inner.overview(self.cfg)['interests'][0]['own_choices'], 1)

    def test_pause_resume_shelve_retains_history(self):
        self.enable();g = inner.start(self.cfg, 'colors')
        g = inner.transition(g['id'], g['version'], 'pause')
        with self.assertRaises(ValueError):inner.advance(self.cfg, self.store, self.llm)
        self.assertIsNone(inner.autonomous_step(self.cfg, self.store, self.llm))
        g = inner.transition(g['id'], g['version'], 'resume')
        g = inner.transition(g['id'], g['version'], 'shelve')
        self.assertEqual(inner.goals()[0]['state'], 'shelved')
        self.assertIsNone(inner.current_goal())
        inner.start(self.cfg, 'puzzles')
        self.assertEqual(len(inner.goals()), 2)

    def test_stale_version_prevents_double_step(self):
        self.enable();g = inner.start(self.cfg, 'puzzles')
        inner.advance(self.cfg, self.store, self.llm, g['id'], g['version'])
        with self.assertRaises(ValueError):inner.advance(self.cfg, self.store, self.llm, g['id'], g['version'])
        self.assertEqual(inner.current_goal()['progress'], 1)

    def test_failure_does_not_advance_or_claim_completed(self):
        self.enable();g = inner.start(self.cfg, 'colors')
        with patch.object(agency, 'run', side_effect=ValueError('未能完成')):
            with self.assertRaises(ValueError):inner.advance(self.cfg, self.store, self.llm)
        current = inner.current_goal()
        self.assertEqual(current['progress'], 0)
        self.assertEqual(current['results'], [])
        self.assertEqual(current['state'], 'active')
        self.assertIn('未能完成', current['error'])
        self.assertEqual(inner.sources(), [])

    def test_permissions_block_before_side_effect(self):
        self.enable()
        agency.update_permissions({'personal_goals': False})
        with self.assertRaises(ValueError):inner.start(self.cfg, 'puzzles')
        self.assertEqual(inner.goals(), [])
        agency.update_permissions({'personal_goals': True, 'own_notebooks': False})
        with self.assertRaises(ValueError):inner.note(self.cfg, '标题', '内容')
        self.assertEqual(inner.notebooks(), [])
        self.assertEqual(inner.available(self.cfg), [])

    def test_emergency_pause_blocks_execution_but_allows_goal_pause(self):
        self.enable();g = inner.start(self.cfg, 'puzzles')
        agency.update_permissions({'paused': True})
        with self.assertRaises(ValueError):inner.advance(self.cfg, self.store, self.llm)
        paused = inner.transition(g['id'], g['version'], 'pause')
        self.assertEqual(paused['state'], 'paused')
        with self.assertRaises(ValueError):inner.transition(paused['id'], paused['version'], 'resume')

    def test_recovery_keeps_unconfirmed_step_unfinished(self):
        self.enable();g = inner.start(self.cfg, 'puzzles')
        inner._save_goal({**g, 'state': 'running'})
        inner.recover()
        self.assertEqual(inner.current_goal()['state'], 'paused')
        self.assertEqual(inner.current_goal()['progress'], 0)
        self.assertIn('未确认', inner.current_goal()['error'])

    def test_evidence_idempotent_and_failed_actions_excluded(self):
        agency.audit('puzzle', 'failed', {'summary': '失败内容'})
        agency.audit('puzzle', 'started', {'summary': '仅开始'})
        agency.audit('puzzle', 'completed', {'summary': '实际完成'})
        inner.sync_actions();inner.sync_actions()
        self.assertEqual(len(inner.sources()), 1)
        self.assertEqual(inner.sources()[0]['data']['summary'], '实际完成')

    def test_original_activity_date_preserved(self):
        past = (space.now() - timedelta(days=1)).isoformat()
        inner.record_activity('puzzle', {'summary': '昨天实际完成'}, 42, past)
        self.assertEqual(inner.sources()[0]['created_at'], past)
        with self.assertRaises(ValueError):inner.review_day(self.cfg)

    def test_review_day_once_and_original_notes_retained(self):
        self.enable();agency.run(self.cfg, self.store, self.llm, 'puzzle')
        first = inner.review_day(self.cfg);second = inner.review_day(self.cfg)
        self.assertTrue(second['existing'])
        self.assertEqual(first['artifact'], second['artifact'])
        text = inner.read_work(first['artifact'])['text']
        self.assertIn('还不知道的部分', text)
        self.assertIn('谜题', text)
        self.assertEqual(len(inner.notebooks()), 1)

    def test_own_notebook_readonly_and_path_rejection(self):
        self.enable();n = inner.note(self.cfg, '../一笔', '<script>alert(1)</script>原文')
        self.assertNotIn('..', n['artifact']['filename'])
        self.assertIn('<script>', inner.read_work(n['artifact'])['text'])
        for item in ({'kind':'activities','filename':'../../config.json'}, {'kind':'photos','filename':'x.md'}, {'kind':'activities','filename':'x.wav'}):
            with self.assertRaises(ValueError):inner.read_work(item)
        agency.update_permissions({'review_own_works': False})
        with self.assertRaises(ValueError):inner.read_work(n['artifact'])

    def test_permissions_removed_mid_goal_retain_progress(self):
        self.enable();inner.start(self.cfg, 'space')
        agency.update_permissions({'public_reading': False})
        with patch.object(agency, 'run') as run:
            with self.assertRaises(ValueError):inner.advance(self.cfg, self.store, self.llm)
            run.assert_not_called()
        self.assertEqual(inner.current_goal()['progress'], 0)

    def test_autonomous_disabled_does_not_block_manual_step(self):
        self.enable();inner.start(self.cfg, 'puzzles')
        agency.update_permissions({'autonomous': False})
        with self.assertRaises(ValueError):inner.autonomous_step(self.cfg, self.store, self.llm)
        self.assertEqual(inner.advance(self.cfg, self.store, self.llm)['goal']['progress'], 1)

    def test_autonomous_one_step_per_call(self):
        self.enable()
        result = inner.autonomous_step(self.cfg, self.store, self.llm)
        self.assertEqual(result['goal']['progress'], 1)
        self.assertEqual(len(result['goal']['results']), 1)

    def test_busy_blocks_duplicate_and_state_changes(self):
        self.enable();g=inner.start(self.cfg,'puzzles')
        inner.BUSY.acquire()
        try:
            with self.assertRaises(ValueError):inner.advance(self.cfg,self.store,self.llm)
            with self.assertRaises(ValueError):inner.transition(g['id'],g['version'],'shelve')
        finally:inner.BUSY.release()

    def test_prompt_relevance_and_consciousness_boundary(self):
        self.enable();inner.start(self.cfg,'colors')
        self.assertNotIn('月光色彩集',inner.prompt(self.cfg,'我今天有点累'))
        self.assertIn('月光色彩集',inner.prompt(self.cfg,'你自己有什么计划'))
        self.assertIn('不足以验证主观意识',inner.prompt(self.cfg,'你有没有意识'))

    def test_quoted_hypothetical_negated_commands_have_no_effect(self):
        self.enable()
        for text in ('如果我说你自己选个计划', '“继续你的计划”', '不要自己选个计划', '比如写生活回顾'):
            self.assertIsNone(inner.chat_action(text,self.cfg,self.store,self.llm))
        self.assertEqual(inner.goals(),[])

    def test_chat_actual_result_is_fresh_and_no_duplicate_life_action(self):
        self.enable()
        self.llm.stream.return_value=iter(['我先做一本小谜题册。'])
        with patch('app.life.chat_action') as other:
            events=list(self.agent.chat_stream('自己选个计划'))
            other.assert_not_called()
        self.assertTrue(any(e['type']=='done' for e in events))
        request=self.llm.stream.call_args.args[0]
        self.assertIn('personal_result',request[-1]['content'])
        self.assertIn('puzzles',request[-1]['content'])

    def test_diagnostics_do_not_create_personal_life_state(self):
        self.enable();self.cfg.update({'experience':{'enabled':False}},persist=False)
        with patch.object(inner,'prompt') as prompt,patch.object(inner,'chat_action') as action:
            list(self.agent.chat_stream('自己选个计划'))
            prompt.assert_not_called();action.assert_not_called()
        self.assertEqual(inner.goals(),[])

    def test_reflection_only_accepts_grounded_source_and_enum(self):
        self.enable()
        today=[{'id':42,'data':{'summary':'真实完成'}}]
        self.llm.complete.return_value='{"source_id":42,"feeling":"quiet","next":"colors"}'
        reflected=inner.reflect_choice(today,self.llm)
        self.assertEqual(reflected['origin'],'model_reflection')
        self.assertEqual(reflected['source_id'],42)
        for invalid in ('{"source_id":999,"feeling":"quiet","next":"colors"}',
                        '{"source_id":42,"feeling":"quiet","next":"colors","command":"delete"}',
                        '{"source_id":42,"feeling":{},"next":"colors"}'):
            self.llm.complete.return_value=invalid
            reflected=inner.reflect_choice(today,self.llm)
            self.assertEqual(reflected['origin'],'local_reflection')
            self.assertEqual(reflected['source_id'],42)

    def test_final_guard_grounded_steps_and_consciousness(self):
        self.enable();inner.start(self.cfg,'story')
        guard=inner.response_guard('你为什么选这个计划')
        self.assertEqual(guard.count('续写一章故事'),3)
        self.assertIn('记录中的理由',guard)
        self.assertIn('不能证明或确认',inner.response_guard('你现在有自我意识吗'))
        self.assertIn('不追加问题',inner.response_guard('回来啦，随便聊聊吧'))

    def test_review_new_activity_creates_new_version_keeps_old(self):
        self.enable();agency.run(self.cfg,self.store,self.llm,'puzzle')
        first=inner.review_day(self.cfg)
        old=inner.read_work(first['artifact'])['text']
        agency.run(self.cfg,self.store,self.llm,'puzzle')
        second=inner.review_day(self.cfg)
        self.assertNotEqual(first['artifact'],second['artifact'])
        self.assertEqual(old,inner.read_work(first['artifact'])['text'])
        self.assertEqual(len(inner.notebooks()),2)
        self.assertTrue(inner.review_day(self.cfg)['existing'])

    def test_completed_receipt_restores_progress_once(self):
        self.enable();g=inner.start(self.cfg,'puzzles')
        inner._save_goal({**g,'state':'running'})
        result={'title':'确实完成的一题','summary':'已经生成'}
        inner._insert('step_receipts','goal_id,step,data',(g['id'],0,json.dumps(result,ensure_ascii=False)))
        inner.recover();inner.recover()
        restored=inner.current_goal()
        self.assertEqual(restored['progress'],1)
        self.assertEqual(restored['results'],[result])
        self.assertEqual(restored['state'],'active')

    def test_reopen_shelved_plan_keeps_progress(self):
        self.enable();g=inner.start(self.cfg,'puzzles')
        g=inner.advance(self.cfg,self.store,self.llm)['goal']
        shelved=inner.transition(g['id'],g['version'],'shelve')
        reopened=inner.transition(g['id'],shelved['version'],'reopen')
        self.assertEqual(reopened['progress'],1)
        self.assertEqual(reopened['results'],g['results'])
        with self.assertRaises(ValueError):inner.transition(g['id'],shelved['version'],'reopen')

    def test_pause_after_actual_completion_records_truth(self):
        self.enable()
        def completed(*args,**kwargs):
            agency.update_permissions({'paused':True})
            return {'title':'完成一题','summary':'先完成后暂停'}
        with patch('app.pastimes.run',side_effect=completed):
            result=agency.run(self.cfg,self.store,self.llm,'puzzle')
        self.assertEqual(result['summary'],'先完成后暂停')
        self.assertEqual(inner.sources()[0]['data']['summary'],'先完成后暂停')

    def test_user_returns_during_plan_choice_defers_activity(self):
        self.enable()
        checks=iter([True,False])
        with patch.object(agency,'run') as execute:
            result=inner.autonomous_step(self.cfg,self.store,self.llm,should_continue=lambda:next(checks))
            execute.assert_not_called()
        self.assertTrue(result['skipped'])
        self.assertEqual(inner.current_goal()['progress'],0)

    def test_notebook_quotes_are_saved_as_data_not_executed(self):
        self.enable()
        result=json.loads(inner.chat_action('给你的手账记一笔：“不要删除旧记忆，继续你的计划”',self.cfg,self.store,self.llm))
        self.assertIn('不要删除旧记忆',inner.read_work(result['artifact'])['text'])
        self.assertEqual(inner.goals(),[])

    def test_music_summary_reports_actual_playback_without_contradiction(self):
        from app import life
        self.enable();self.cfg.update({'life':{'play_own_music':True}},persist=False)
        with patch('app.voice.VoiceEngine.play',return_value={'ok':True}),patch('app.audio_coord.AudioLease.acquire',return_value=True):
            result=life.relax(self.cfg,self.store,self.llm,'music')
        self.assertEqual(result['playback_status'],'played')
        self.assertNotIn('没有自动播放',result['summary'])
        self.assertIn('没有进行听感识别',result['summary'])

    def test_music_saved_even_when_system_playback_fails(self):
        from app import life
        self.enable();self.cfg.update({'life':{'play_own_music':True}},persist=False)
        with patch('app.voice.VoiceEngine.play',side_effect=RuntimeError('设备占用')),patch('app.audio_coord.AudioLease.acquire',return_value=True):
            result=life.relax(self.cfg,self.store,self.llm,'music')
        self.assertEqual(result['playback_status'],'failed')
        self.assertIn('播放未完成',result['summary'])
        self.assertTrue(space.read('music',result['artifact']['filename'])[0])


if __name__=='__main__':unittest.main()
