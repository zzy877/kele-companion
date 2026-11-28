import unittest
import xml.etree.ElementTree as ET
from contextlib import closing
from app import creative_journeys as c, cozy_pastimes as j, agency, leisure, own_space, self_life, inner_life, mind
import test_companion


class MazeRules(unittest.TestCase):
    def test_perfect_mazes(self):
        for seed in range(40):
            edges,route=c.make_maze(seed);opened={tuple(sorted(e)) for e in edges}
            self.assertEqual(len(opened),80);self.assertEqual(route[0],0);self.assertEqual(route[-1],80)
            self.assertEqual(len(route),len(set(route)))
            for a,b in edges:self.assertIn(abs(a-b),(1,9));self.assertTrue(abs(a-b)!=1 or a//9==b//9)
            for a,b in zip(route,route[1:]):self.assertIn(tuple(sorted((a,b))),opened)
            seen={0}
            while True:
                more=seen|{b for a,b in edges if a in seen}|{a for a,b in edges if b in seen}
                if more==seen:break
                seen=more
            self.assertEqual(len(seen),81)

    def test_reproducible_and_different(self):
        self.assertEqual(c.make_maze('a'),c.make_maze('a'))
        self.assertNotEqual(c.make_maze('a'),c.make_maze('b'))


class Journeys(unittest.TestCase):
    setUp=test_companion.Companion.setUp
    tearDown=test_companion.Companion.tearDown

    def test_maze_resume_and_finish(self):
        first=c.maze(self.cfg,self.store,self.llm);old=first['game'];last=old
        while last['state']!='finished':
            last=c.maze(self.cfg,self.store,self.llm)['game'];self.assertEqual(last['id'],old['id'])
        self.assertEqual(last['cursor'],len(last['route'])-1)
        self.assertNotEqual(c.maze(self.cfg,self.store,self.llm)['game']['id'],old['id'])
        with closing(j.database()) as db:self.assertEqual(db.execute('SELECT data FROM snapshots WHERE id=?',(old['version'],)).fetchone()[0],__import__('json').dumps({k:v for k,v in old.items() if k!='version'},ensure_ascii=False))

    def test_artifacts_parse_and_source_retained(self):
        for f in (c.maze,c.mosaic):
            r=f(self.cfg,self.store,self.llm);ET.fromstring(own_space.read('activities',r['preview']['filename'])[0])
            self.assertIn('```json',own_space.read('activities',r['artifact']['filename'])[0].decode())

    def test_mosaic_variety(self):
        items=[c.mosaic(self.cfg,self.store,self.llm) for _ in range(4)]
        self.assertEqual(len({i['progress']['theme'] for i in items}),4)
        for i in items:self.assertEqual(len(i['progress']['cells']),320);self.assertTrue(all(0<=v<4 for v in i['progress']['cells']))

    def test_permissions(self):
        agency.update_permissions({'own_games':False,'own_atelier':False})
        for f in (c.maze,c.mosaic):
            with self.assertRaises(ValueError):f(self.cfg,self.store,self.llm)
        self.assertEqual(own_space.listing('activities'),[])

    def test_scheduling_wishes_and_cooldown(self):
        for index,kind in enumerate(('maze','mosaic'),900):
            self_life.propose(self.cfg,kind);r=agency.run(self.cfg,self.store,self.llm,kind)
            self.assertEqual(r['activity'],kind)
            self.assertEqual(next(w for w in self_life.wishes() if w['kind']==kind)['state'],'fulfilled')
            mind.attempt(kind,'failed','action:'+str(index),error_type='OSError');self.assertTrue(mind.recovery(kind)['cooling'])

    def test_plan_and_immutable_steps(self):
        goal=inner_life.start(self.cfg,'pixels')
        for _ in range(3):inner_life.advance(self.cfg,self.store,self.llm)
        self.assertEqual(inner_life.current_goal()['id'],goal['id']);self.assertEqual(j.latest('mosaic')['pages'],3)

    def test_no_model_or_devices(self):
        self.llm.reset_mock()
        for kind in ('maze','mosaic'):leisure.run(self.cfg,self.store,self.llm,kind)
        self.llm.stream.assert_not_called();self.llm.complete.assert_not_called()
