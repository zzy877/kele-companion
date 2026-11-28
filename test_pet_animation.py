import json
from pathlib import Path
import random
import unittest
from PIL import Image
from desktop_pet import Bounds, PetMotion
from pet_animation import GESTURES, PetAnimator, SpriteBank

DIRECTORY = Path(__file__).parent / 'web/pet-motion-v4'
MANIFEST = json.loads((DIRECTORY / 'manifest.json').read_text(encoding='utf-8'))


class AnimationTests(unittest.TestCase):
    def make(self):
        return PetAnimator(MANIFEST['clips'], random.Random(23))

    def test_sitting_finishes_rising_before_walking(self):
        animator = self.make()
        for _ in range(200): animator.update(.04, 'focused')
        self.assertTrue(animator.seated)
        animator.update(.04, 'walking')
        self.assertEqual(animator.clip, 'standup')
        self.assertFalse(animator.can_move)
        for _ in range(55): animator.update(.04, 'walking')
        self.assertTrue(animator.can_move)
        self.assertFalse(animator.seated)

    def test_request_rises_then_completes_and_sits(self):
        animator = self.make()
        for _ in range(200): animator.update(.04, 'focused')
        animator.request('wave')
        seen = []
        for _ in range(260):
            animator.update(.04, 'resting')
            if not seen or seen[-1] != animator.clip: seen.append(animator.clip)
        self.assertEqual(seen[:3], ['standup', 'wave', 'sitdown'])
        self.assertEqual(seen[-1], 'sit')

    def test_focus_does_not_schedule_gestures(self):
        animator = self.make()
        for _ in range(9000):
            animator.update(.04, 'focused')
            self.assertNotIn(animator.clip, GESTURES)
            self.assertFalse(animator.can_move)

    def test_request_is_bounded_and_validated(self):
        animator = self.make()
        for _ in range(1000): animator.request('happy')
        self.assertEqual(animator.pending, 'happy')
        with self.assertRaises(ValueError): animator.request('invalid')

    def test_walk_phase_tracks_actual_distance(self):
        animator = self.make()
        animator.update(.04,'walking')
        for _ in range(20): animator.update(.04,'walking',distance=0)
        self.assertEqual(animator.frame()[1], 0)
        animator.update(.04,'walking',distance=15.6)
        self.assertEqual(animator.frame()[1], int(.3/MANIFEST['clips']['walk']['duration']*MANIFEST['clips']['walk']['frames']))

    def test_turn_finishes_before_movement_and_changes_facing(self):
        animator = self.make()
        animator.update(.04,'walking',-1)
        self.assertEqual(animator.clip, 'turn')
        self.assertFalse(animator.can_move)
        self.assertEqual(animator.frame()[2], 1)
        for _ in range(11): animator.update(.04,'walking',-1)
        self.assertEqual(animator.frame()[2], -1)
        for _ in range(11): animator.update(.04,'walking',-1)
        self.assertTrue(animator.can_move)

    def test_idle_gestures_vary_and_are_spaced(self):
        animator=self.make(); events=[]; last=None
        for i in range(10000):
            animator.update(.04,'resting')
            if animator.clip in GESTURES and animator.clip!=last: events.append((i*.04,animator.clip))
            last=animator.clip
        self.assertGreater(len(events), 5)
        for (ta,a),(tb,b) in zip(events,events[1:]):
            self.assertGreater(tb-ta,20)
            self.assertNotEqual(a,b)

    def test_sleep_gap_cannot_skip_an_entire_gesture(self):
        animator=self.make();animator.request('stretch');animator.update(.04,'resting')
        animator.update(600,'resting')
        self.assertEqual(animator.clip,'stretch')
        self.assertLessEqual(animator.elapsed,.15)

    def test_travel_eases_and_small_trip_never_overshoots(self):
        motion=PetMotion(0,0,220,320,Bounds(0,0,228,500),rng=random.Random(8))
        motion.wander(); end=motion.target
        for i in range(60):
            motion.step(.01,i*.01)
            self.assertLessEqual(motion.x,end+.00001)
        motion=PetMotion(0,0,220,320,Bounds(0,0,1500,1000),rng=random.Random(8))
        motion.wander();motion.step(.04,0)
        first=motion.x
        for i in range(12): motion.step(.04,i*.04)
        previous=motion.x;motion.step(.04,1)
        self.assertLess(first,motion.x-previous)

    def test_atlases_have_distinct_frames_and_clear_margin(self):
        m=MANIFEST;w,h=m['width'],m['height']
        for name,clip in m['clips'].items():
            with self.subTest(clip=name), Image.open(DIRECTORY/(name+'.png')) as atlas:
                self.assertEqual(atlas.size,(w*m['columns'],h*((clip['frames']+m['columns']-1)//m['columns'])))
                frames=[]
                for i in range(clip['frames']):
                    x,y=i%m['columns']*w,i//m['columns']*h
                    frame=atlas.crop((x,y,x+w,y+h));box=frame.getbbox()
                    self.assertIsNotNone(box)
                    self.assertTrue(0<box[0]<box[2]<w and 0<box[1]<box[3]<h,(name,i,box))
                    frames.append(frame.tobytes())
                self.assertGreater(len(set(frames)),clip['frames']//2)

    def test_frame_cache_and_atlas_cache_are_bounded(self):
        bank=SpriteBank(DIRECTORY,1,tk_images=False)
        try:
            for name,clip in MANIFEST['clips'].items():
                for i in range(clip['frames']): bank.get(name,i,1)
            self.assertLessEqual(len(bank.cache),112)
            self.assertLessEqual(len(bank.atlases),3)
            self.assertEqual(bank.get('walk',0).size,bank.get('sit',0).size)
        finally: bank.close()


if __name__ == '__main__': unittest.main()
