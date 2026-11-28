import json,random,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from app import pair_garden as p,own_space as space,cozy_pastimes as journal,agency,leisure,self_life,inner_life
from app.config import Config
from app.db import Store
class PairPractice(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.patch=patch.object(space,'ROOT',Path(self.tmp.name)/'own');self.patch.start()
    def tearDown(self):self.patch.stop();self.tmp.cleanup()
    def test_seeded_game_valid(self):
        for seed in range(20):self.assertTrue(p.valid(p.new_game(seed)))
    def test_malformed_snapshot_rejected(self):
        for field,value in [('cards',[False]*16),('matched',[{}]),('matched',[False]),('known',{'01':3}),('turns',True),('state','completed')]:
            state=p.new_game(1);state[field]=value;self.assertFalse(p.valid(state))
    def test_policy_uses_known_pair(self):
        positions,why=p.choose({'0':3,'6':3},[],random.Random(4));self.assertEqual(positions,[0,6])
    def test_hidden_layout_not_policy_input(self):
        import inspect
        self.assertEqual(list(inspect.signature(p.choose).parameters),['known','matched','rng'])
    def test_distinct_cards(self):
        for seed in range(20):
            positions,_=p.choose({},[],random.Random(seed));self.assertEqual(len(set(positions)),2)
    def test_complete_run_and_no_original_edits(self):
        first=p.pairs(None,None,None);old=journal.latest('pairs');conn=journal.database();snapshot=conn.execute('SELECT data FROM snapshots WHERE id=?',(old['version'],)).fetchone()[0];conn.close()
        for _ in range(20):
            result=p.pairs(None,None,None)
            if result['game']['state']=='finished':break
        self.assertEqual(result['game']['matched_pairs'],8)
        conn=journal.database();self.assertEqual(conn.execute('SELECT data FROM snapshots WHERE id=?',(old['version'],)).fetchone()[0],snapshot);conn.close()
    def test_public_receipt_has_no_hidden_cards(self):
        result=p.pairs(None,None,None);self.assertNotIn('cards',result['game']);self.assertNotIn('known',result['game'])
    def test_artifacts_created(self):
        result=p.pairs(None,None,None)
        for key in ('artifact','preview'):
            artifact=result[key];content,_=space.read(artifact['kind'],artifact['filename']);self.assertTrue(content)
    def test_invalid_snapshot_preserved(self):
        state=p.new_game(4);state['cards'][0]=99;journal.save('pairs',state)
        with self.assertRaises(ValueError):p.pairs(None,None,None)
        self.assertEqual(journal.latest('pairs')['cards'][0],99)
    def test_permission_enforced(self):
        agency.update_permissions({'own_games':False})
        with self.assertRaises(ValueError):p.pairs(None,None,None)
        self.assertIsNone(journal.latest('pairs'))
    def test_full_activity_evidence(self):
        cfg=Config(Path(self.tmp.name)/'cfg.json');store=Store(Path(self.tmp.name)/'qa.db',wal=False)
        try:
            result=agency.run(cfg,store,None,'pairs');self.assertEqual(leisure.rows('creations',1)[0]['kind'],'pairs');self.assertEqual(inner_life.sources(1)[0]['data']['activity'],'pairs')
            self.assertIn('pairs',self_life.available(cfg));self.assertIn('pairbook',inner_life.available(cfg))
        finally:store.close_all()
    def test_wish_fulfilled_by_real_activity_only(self):
        cfg=Config(Path(self.tmp.name)/'cfg.json');store=Store(Path(self.tmp.name)/'qa.db',wal=False)
        try:
            wish=self_life.propose(cfg,'pairs');self.assertEqual(wish['state'],'pending')
            result=self_life.execute(cfg,store,None,wish['id'],wish['version'])
            self.assertEqual(result['wish']['state'],'fulfilled');self.assertIsInstance(result['wish']['fulfilled_source'],int)
        finally:store.close_all()
    def test_plan_three_sessions_and_collection(self):
        cfg=Config(Path(self.tmp.name)/'cfg.json');store=Store(Path(self.tmp.name)/'qa.db',wal=False)
        try:
            goal=inner_life.start(cfg,'pairbook')
            for _ in range(4):inner_life.advance(cfg,store,None)
            finished=inner_life.goals()[0]
            self.assertEqual(finished['progress'],4);self.assertEqual(finished['state'],'completed')
            self.assertIn('3份真实活动',finished['results'][-1]['summary'])
        finally:store.close_all()
