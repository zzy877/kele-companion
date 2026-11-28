"""独处娱乐回归：使用临时作品、数据库，不启动真实浏览器或音箱。"""
import io,json,wave,hashlib
import unittest
from unittest.mock import patch,Mock
from app import leisure as l,agency as a,inner_life,own_space as space
import test_companion

class Leisure(unittest.TestCase):
    setUp=test_companion.Companion.setUp
    tearDown=test_companion.Companion.tearDown
    def enable(self):self.cfg.update({'computer':{'enabled':True},'life':{'enabled':True,'creative_activities':True,'play_own_music':False}},persist=False)

    def test_standard_merges_once_per_step(self):
        result,score=l.move([2,2,2,2]+[0]*12,'left')
        self.assertEqual(result[:4],[4,4,0,0]);self.assertEqual(score,8)
        self.assertEqual(l.move([4,4,8,0]+[0]*12,'left')[0][:4],[8,8,0,0])

    def test_directions_and_sum_conservation(self):
        board=[2,2,0,0,4,4,0,0,0,0,0,0,0,0,0,0]
        for direction in ('left','right','up','down'):
            result,score=l.move(board,direction);self.assertEqual(sum(result),sum(board));self.assertGreaterEqual(score,0)
        self.assertEqual(l.move(board,'right')[0][:4],[0,0,0,4])
        with self.assertRaises(ValueError):l.move(board,'delete')

    def test_full_unmergeable_board_is_finished(self):
        self.assertEqual(l.moves([2,4,2,4,4,2,4,2,2,4,2,4,4,2,4,2]),{})

    def test_saved_game_continues_and_actual_trace(self):
        self.enable();first=a.run(self.cfg,self.store,self.llm,'arcade');g=first['game']
        second=a.run(self.cfg,self.store,self.llm,'arcade')['game']
        if g['state']=='playing':self.assertEqual(g['id'],second['id']);self.assertGreater(second['moves'],g['moves'])
        text=space.read('activities',first['artifact']['filename'])[0].decode()
        self.assertIn('moves_this_session',text);self.assertLessEqual(first['game']['moves'],36)
        self.assertIn('arcade',inner_life.sources()[0]['data']['activity'])

    def test_personal_best_keeps_old_high_score(self):
        l.save_game({'id':'old','score':9999,'board':[0]*16,'moves':1,'state':'finished'})
        for i in range(102):l.save_game({'id':'new','score':i,'board':[0]*16,'moves':i,'state':'playing'})
        self.assertEqual(l.overview()['personal_best'],9999)

    def test_theme_changes_and_preserves_previous_art(self):
        self.enable();first=a.run(self.cfg,self.store,self.llm,'atelier')
        old=space.read('activities',first['artifact']['filename'])[0]
        second=a.run(self.cfg,self.store,self.llm,'atelier')
        self.assertNotEqual(first['theme'],second['theme'])
        self.assertEqual(old,space.read('activities',first['artifact']['filename'])[0])
        self.assertNotIn(b'<script',old);self.assertIn(b'<svg',old)

    def test_sound_duration_and_readonly_originals(self):
        self.enable();old=space.create('activities','旧原文','不许改')
        before=hashlib.sha256(space.read('activities',old['filename'])[0]).hexdigest()
        result=a.run(self.cfg,self.store,self.llm,'soundscape')
        raw,_=space.read('music',result['artifact']['filename'])
        with wave.open(io.BytesIO(raw),'rb') as audio:
            self.assertEqual(audio.getframerate(),16000);self.assertEqual(audio.getnframes(),288000)
        self.assertIn('未录制现场',result['summary'])
        self.assertEqual(before,hashlib.sha256(space.read('activities',old['filename'])[0]).hexdigest())

    def test_each_permission_blocks_its_executor(self):
        self.enable()
        for kind,permission in (('arcade','own_arcade'),('atelier','own_atelier'),('soundscape','own_soundscapes')):
            a.update_permissions({permission:False})
            with self.assertRaises(ValueError):a.run(self.cfg,self.store,self.llm,kind)
        self.assertEqual(l.rows('creations'),[])

    def test_emergency_pause_before_browser_or_audio(self):
        self.enable();a.update_permissions({'paused':True})
        with patch.object(l.os,'startfile',create=True) as opener:
            with self.assertRaises(ValueError):l.open_studio(self.cfg)
            opener.assert_not_called()
        with self.assertRaises(ValueError):l.play(self.cfg,self.store,1)

    def test_open_studio_uses_fixed_local_url(self):
        self.enable()
        with patch.object(l.os,'name','nt'),patch.object(l.os,'startfile',create=True) as opener:
            result=l.open_studio(self.cfg)
            opener.assert_called_once_with(f'http://127.0.0.1:{self.cfg.get("server","port")}/studio.html')
        self.assertIn('尚未确认',result['summary'])
        self.assertEqual(len(l.rows('desktop_visits')),1)

    def test_voice_blocks_audio_before_playback(self):
        from app.util_time import iso,now
        from datetime import timedelta
        self.enable();n=a.run(self.cfg,self.store,self.llm,'soundscape')
        self.store.set_state('hub_voice_until',iso(now()+timedelta(minutes=1)))
        with patch('app.voice.VoiceEngine.play') as play:
            with self.assertRaises(ValueError):l.play(self.cfg,self.store,n['creation_id'])
            play.assert_not_called()

    def test_audio_requires_existing_sound_id_not_file_path(self):
        self.enable()
        for value in ('C:/notes.wav',True,999):
            with self.assertRaises(ValueError):l.play(self.cfg,self.store,value)

    def test_playback_uses_generated_bytes_and_records_completion(self):
        self.enable();n=a.run(self.cfg,self.store,self.llm,'soundscape')
        with patch('app.audio_coord.AudioLease.acquire',return_value=True),patch('app.voice.VoiceEngine.play',return_value={'ok':True}) as play:
            result=l.play(self.cfg,self.store,n['creation_id'])
            self.assertTrue(play.call_args.kwargs['audio'].startswith(b'RIFF'))
        self.assertIn('不代表模型识别',result['summary'])
        self.assertEqual(a.actions()[0]['kind'],'own_media_playback')

    def test_selection_variety_and_disabled_choices(self):
        self.enable();selected=[]
        for _ in range(5):
            kind,reason=l.choose(self.cfg,self.store);selected.append(kind)
            l.append('decisions','kind,reason,data',(kind,reason,'{}'))
        self.assertEqual(len(set(selected)),5)
        a.update_permissions({'own_arcade':False,'own_atelier':False,'own_soundscapes':False})
        for _ in range(5):self.assertNotIn(l.choose(self.cfg,self.store)[0],l.KINDS)

    def test_low_energy_selects_rest(self):
        a.save_state('rhythm',{'at':space.now().isoformat(),'energy':.2,'curiosity':.7})
        self.assertEqual(l.choose(self.cfg,self.store)[0],'rest')

    def test_paused_plan_kept_while_other_hobbies_available(self):
        self.enable();g=inner_life.start(self.cfg,'story');inner_life.transition(g['id'],g['version'],'pause')
        self.assertNotEqual(l.choose(self.cfg,self.store)[0],'plan')
        self.assertEqual(inner_life.current_goal()['state'],'paused')

    def test_auto_selection_skips_when_user_returns(self):
        self.enable();engine=Mock(config=self.cfg,store=self.store,agent=self.agent)
        with patch.object(a,'run') as run:
            result=l.autonomous(engine,lambda:False);run.assert_not_called()
        self.assertTrue(result['skipped'])

    def test_auto_opens_studio_at_most_once_day(self):
        self.enable();engine=Mock(config=self.cfg,store=self.store,agent=self.agent)
        def opened(config):l.append('desktop_visits','data',('{}',));return {'summary':'请求打开'}
        with patch.object(l,'choose',return_value=('atelier','换个方向')),patch.object(l,'open_studio',side_effect=opened) as opener:
            l.autonomous(engine,lambda:True);l.autonomous(engine,lambda:True)
            self.assertEqual(opener.call_count,1)

    def test_failure_logged_without_completed_creation(self):
        self.enable();engine=Mock(config=self.cfg,store=self.store,agent=self.agent)
        with patch.object(l,'choose',return_value=('atelier','换个方向')),patch.object(a,'run',side_effect=ValueError('失败')):
            with self.assertRaises(ValueError):l.autonomous(engine,lambda:True)
        self.assertTrue(l.rows('decisions')[0]['data']['failed']);self.assertEqual(l.rows('creations'),[])

    def test_new_goal_types_use_capabilities(self):
        self.enable();self.assertIn('gallery',inner_life.available(self.cfg))
        a.update_permissions({'own_atelier':False});self.assertNotIn('gallery',inner_life.available(self.cfg))
        self.assertIn('ambience',inner_life.available(self.cfg))

    def test_quoted_hobby_request_not_executed(self):
        self.enable()
        self.assertIsNone(inner_life.chat_action('如果你说“打开你的工作室”',self.cfg,self.store,self.llm))
        self.assertEqual(l.rows('desktop_visits'),[])

    def test_followup_context_distinguishes_total_and_session_moves(self):
        self.enable();a.run(self.cfg,self.store,self.llm,'arcade');result=a.run(self.cfg,self.store,self.llm,'arcade')
        context=inner_life.response_guard('刚才那局多少分，实际几步？')
        self.assertIn('这局累计步数',context)
        self.assertIn('"moves": '+str(result['game']['moves']),context)
        self.assertIn('"score": '+str(result['game']['score']),context)
        self.assertIn('created_at',context)

if __name__=='__main__':unittest.main()
