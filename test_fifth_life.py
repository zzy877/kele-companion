import hashlib,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from app import own_space as space,sudoku_garden as game,agency,leisure,inner_life as inner,self_life
from app.config import Config
from app.db import Store
class LifeTraining(unittest.TestCase):
 def setUp(self):
  self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup);self.root=Path(self.t.name)
  p=patch.object(space,'ROOT',self.root/'own');p.start();self.addCleanup(p.stop)
  self.cfg=Config(self.root/'cfg.json');self.cfg.update({'life':{'enabled':True,'creative_activities':True}},persist=False)
  self.store=Store(self.root/'qa.db',wal=False);self.addCleanup(self.store.close_all)
 def test_fifty_games_have_unique_valid_solutions(self):
  for i in range(50):
   s=game.new_game(str(i));a=game.solutions(s['board']);self.assertEqual(len(a),1);self.assertTrue(game.valid(a[0],complete=True));self.assertGreaterEqual(s['board'].count(0),6)
 def test_candidates_obey_row_column_box(self):
  s=game.new_game('candidate');board=s['board'];solution=game.solutions(board)[0]
  for i,v in enumerate(board):
   if not v:self.assertIn(solution[i],game.candidates(board,i))
 def test_malformed_boards_are_rejected(self):
  for b in ([1]*16,[0]*15,[False]*16,[5]+[0]*15):self.assertFalse(game.valid(b));self.assertEqual(game.solutions(b),[])
 def test_progress_continues_and_original_artifacts_stay(self):
  a=agency.run(self.cfg,self.store,None,'sudoku');old=space.read(a['artifact']['kind'],a['artifact']['filename'])[0]
  b=agency.run(self.cfg,self.store,None,'sudoku');self.assertEqual(a['game']['id'],b['game']['id']);self.assertGreater(b['game']['moves'],a['game']['moves'])
  self.assertEqual(old,space.read(a['artifact']['kind'],a['artifact']['filename'])[0]);self.assertNotEqual(a['artifact'],b['artifact'])
  self.assertEqual(len(inner.sources()),2);self.assertEqual(inner.sources()[0]['data']['activity'],'sudoku')
 def test_real_game_finishes_correctly_and_starts_new_one(self):
  result=agency.run(self.cfg,self.store,None,'sudoku');identifier=result['game']['id']
  for _ in range(5):
   if result['game']['state']=='finished':break
   result=agency.run(self.cfg,self.store,None,'sudoku')
  self.assertEqual(result['game']['state'],'finished');self.assertTrue(game.valid(result['game']['board'],complete=True))
  self.assertNotEqual(agency.run(self.cfg,self.store,None,'sudoku')['game']['id'],identifier)
 def test_permission_disabled_prevents_files(self):
  agency.update_permissions({'own_games':False});before=list(space.folder('activities').iterdir())
  with self.assertRaises(ValueError):game.sudoku(self.cfg,self.store,None)
  self.assertEqual(before,list(space.folder('activities').iterdir()));self.assertNotIn('sudoku',self_life.available(self.cfg));self.assertNotIn('numbers',inner.available(self.cfg))
 def test_wish_fulfilled_only_by_real_activity(self):
  wish=self_life.propose(self.cfg,'sudoku');self.assertEqual(wish['state'],'pending')
  agency.run(self.cfg,self.store,None,'sudoku');updated=next(w for w in self_life.wishes() if w['id']==wish['id']);self.assertEqual(updated['state'],'fulfilled')
 def test_activity_reaches_gallery(self):
  agency.run(self.cfg,self.store,None,'sudoku');o=leisure.overview();self.assertEqual(o['creations'][0]['kind'],'sudoku');self.assertEqual(o['creations'][0]['data']['game']['moves'],3)
 def test_multi_step_plan_collects_new_artifacts_only(self):
  goal=inner.start(self.cfg,'numbers');self.assertEqual(goal['progress'],0)
  for _ in range(4):result=inner.advance(self.cfg,self.store,None)
  self.assertEqual(result['goal']['state'],'completed');self.assertEqual(len(result['goal']['results']),4)
  self.assertIn('3份真实活动',result['summary']);self.assertEqual(len(inner.sources()),3)
 def test_direct_chat_can_start_sudoku(self):
  result=json.loads(inner.chat_action('解几格小数独',self.cfg,self.store,None));self.assertEqual(result['activity'],'sudoku');self.assertIn('剩余',result['summary'])
