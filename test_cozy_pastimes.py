import json
from contextlib import closing
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch
from app import cozy_pastimes as c, leisure, agency, own_space, mind, self_life, inner_life
import test_companion


class BoardRules(unittest.TestCase):
    def initial(self):
        board=[0]*36;board[14]=board[21]=1;board[15]=board[20]=-1;return board

    def test_start_has_four_moves(self):
        self.assertEqual(len(c.legal(self.initial(),1)),4)
        self.assertEqual(len(c.legal(self.initial(),-1)),4)

    def test_no_row_wrap(self):
        board=[0]*36;board[4]=1;board[5]=-1
        self.assertEqual(c.flips(board,6,1),[])

    def test_play_is_immutable_and_conserves_occupied_growth(self):
        board=self.initial();copy=list(board);pos=c.choose(board,1);result=c.apply(board,pos,1)
        self.assertEqual(board,copy);self.assertEqual(result.count(0),31)
        self.assertGreater(result.count(1),board.count(1))

    def test_invalid_moves_rejected(self):
        with self.assertRaises(ValueError):c.apply(self.initial(),0,1)
        self.assertEqual(c.flips(self.initial(),-1,1),[])

    def test_corner_is_preferred(self):
        board=[0]*36;board[1]=-1;board[2]=1;board[13]=1;board[14]=-1
        self.assertEqual(c.choose(board,1),0)

    def test_complete_game_terminates_legally(self):
        board=self.initial();player=1;steps=0
        while c.legal(board,1) or c.legal(board,-1):
            move=c.choose(board,player)
            if move is not None:board=c.apply(board,move,player);steps+=1
            player=-player
            self.assertLessEqual(steps,32)
        self.assertEqual(board.count(1)+board.count(-1),4+steps)


class OwnJourneys(unittest.TestCase):
    setUp=test_companion.Companion.setUp
    tearDown=test_companion.Companion.tearDown

    def test_sessions_resume_and_keep_every_snapshot(self):
        first=leisure.run(self.cfg,self.store,self.llm,'reversi')
        second=leisure.run(self.cfg,self.store,self.llm,'reversi')
        self.assertEqual(first['game']['id'],second['game']['id'])
        self.assertGreater(second['game']['moves'],first['game']['moves'])
        self.assertLessEqual(second['steps_this_session'],12)
        with closing(c.database()) as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0],2)
        self.assertTrue(own_space.read('activities',first['artifact']['filename'])[0])

    def test_actual_trace_matches_state(self):
        result=c.reversi(self.cfg,self.store,self.llm)
        content=own_space.read('activities',result['artifact']['filename'])[0].decode().replace('\r\n','\n')
        data=json.loads(content.split('```json\n')[1].split('```')[0])
        self.assertEqual(len([s for s in data['trace'] if not s.get('pass')]),result['steps_this_session'])
        self.assertEqual(result['game']['moves'],result['steps_this_session'])
        ET.fromstring(own_space.read('activities',result['preview']['filename'])[0])

    def test_stargazing_visits_all_before_repeating(self):
        pages=[c.stargazing(self.cfg,self.store,self.llm) for _ in range(6)]
        self.assertEqual(len({r['theme'] for r in pages}),6)
        self.assertEqual(c.latest('stargazing')['pages'],6)
        self.assertEqual(len(c.latest('stargazing')['seen']),6)
        self.assertEqual(c.stargazing(self.cfg,self.store,self.llm)['progress']['pages'],7)

    def test_star_art_is_valid_and_honest(self):
        result=c.stargazing(self.cfg,self.store,self.llm)
        svg=own_space.read('activities',result['preview']['filename'])[0]
        ET.fromstring(svg);self.assertIn('非实时星空',svg.decode())
        self.assertIn('不是通过摄像头',result['summary'])

    def test_closed_permission_blocks_new_work(self):
        agency.update_permissions({'own_games':False,'own_atelier':False})
        with self.assertRaises(ValueError):c.reversi(self.cfg,self.store,self.llm)
        with self.assertRaises(ValueError):c.stargazing(self.cfg,self.store,self.llm)
        self.assertEqual(own_space.listing('activities'),[])

    def test_both_activities_are_accounted_in_existing_scheduler(self):
        for kind in ('reversi','stargazing'):
            result=agency.run(self.cfg,self.store,self.llm,kind)
            self.assertEqual(result['activity'],kind)
            self.assertTrue(any(a['kind']==kind and a['status']=='completed' for a in agency.actions()))

    def test_no_external_devices_or_model_used(self):
        self.llm.reset_mock()
        for action in (c.reversi,c.stargazing):action(self.cfg,self.store,self.llm)
        self.llm.stream.assert_not_called()
        self.assertIn('reversi',leisure.overview()['journeys'])

    def test_finished_game_starts_new_without_erasing_old(self):
        old=c.save('reversi',{'id':'old-game','board':[1]*36,'player':-1,'moves':32,'state':'finished'})
        new=c.reversi(self.cfg,self.store,self.llm)['game']
        self.assertNotEqual(new['id'],'old-game')
        with closing(c.database()) as db:
            self.assertIn('old-game',db.execute('SELECT data FROM snapshots WHERE id=?',(old['version'],)).fetchone()[0])

    def test_new_hobbies_respect_failure_cooling_and_feedback(self):
        for i,kind in enumerate(('reversi','stargazing'),1):
            mind.attempt(kind,'failed',f'action:{i}',error_type='OSError')
            self.assertTrue(mind.recovery(kind)['cooling'])
            self.assertNotIn(kind,mind.candidates([kind,'rest']))
            mind.suggest(kind,'encourage')
        prefs={p['kind']:p for p in mind.preferences()}
        self.assertTrue(all(prefs[k]['suggestion']=='encourage' for k in ('reversi','stargazing')))

    def test_new_hobby_wish_is_fulfilled_only_by_real_activity(self):
        wish=self_life.propose(self.cfg,'reversi')
        self.assertEqual(wish['state'],'pending')
        agency.run(self.cfg,self.store,self.llm,'reversi')
        after=self_life.wishes()[0];self.assertEqual(after['state'],'fulfilled')
        self.assertTrue(after['fulfilled_source'])

    def test_new_long_term_plan_retains_all_three_sessions(self):
        goal=inner_life.start(self.cfg,'skybook')
        for _ in range(3):inner_life.advance(self.cfg,self.store,self.llm)
        current=inner_life.current_goal();self.assertEqual(current['id'],goal['id']);self.assertEqual(current['progress'],3)
        self.assertEqual(c.latest('stargazing')['pages'],3)
