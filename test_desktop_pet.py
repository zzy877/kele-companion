import random
import unittest

from desktop_pet import Bounds, PetMotion, clamp_position, nearest_area


class MotionTests(unittest.TestCase):
    def make(self, roaming=True):
        return PetMotion(300, 600, 220, 320, Bounds(0, 0, 1280, 960), roaming, random.Random(7))

    def test_clamp_respects_work_area_and_window_size(self):
        self.assertEqual(clamp_position(5000, 5000, 220, 320, Bounds(0, 0, 1280, 960)), (1060, 640))
        self.assertEqual(clamp_position(-20, -20, 220, 320, Bounds(0, 0, 1280, 960)), (0, 0))

    def test_negative_monitor_coordinates(self):
        area = Bounds(-1920, -200, 0, 880)
        self.assertEqual(clamp_position(-3000, -500, 220, 320, area), (-1920, -200))
        self.assertEqual(nearest_area(-300, 20, [Bounds(0, 0, 1280, 960), area]), area)

    def test_sustained_movement_never_leaves_screen(self):
        motion = self.make()
        seen = set()
        for i in range(12000):
            motion.step(.04, i * .04)
            self.assertTrue(0 <= motion.x <= 1060)
            self.assertTrue(0 <= motion.y <= 640)
            seen.add(motion.state)
        self.assertIn('walking', seen); self.assertIn('resting', seen)

    def test_cursor_proximity_pauses_in_place(self):
        motion = self.make(); motion.wander(); before = motion.x
        for i in range(50): motion.step(.04, i * .04, True)
        self.assertEqual(motion.x, before); self.assertEqual(motion.state, 'waiting')

    def test_dragging_overrides_automatic_walking(self):
        motion = self.make(); motion.wander(); motion.dragging = True; before = motion.x
        motion.step(.1, 4)
        self.assertEqual(motion.x, before); self.assertEqual(motion.state, 'carried')

    def test_explicit_rest_does_not_resume_itself(self):
        motion = self.make(False); before = motion.x
        for i in range(2000): motion.step(.1, i * .1)
        self.assertEqual(motion.x, before); self.assertEqual(motion.state, 'resting')

    def test_focus_pauses_and_then_expires(self):
        motion = self.make(); motion.wander(); motion.focus_until = 20; before = motion.x
        for i in range(100): motion.step(.1, i * .1)
        self.assertEqual(motion.x, before); self.assertEqual(motion.state, 'focused')
        for i in range(100): motion.step(.1, 21 + i * .1)
        self.assertNotEqual(motion.x, before)

    def test_sleep_resume_does_not_jump(self):
        motion = self.make(); motion.wander(); before = motion.x
        motion.step(600, 600)
        self.assertLessEqual(abs(motion.x - before), motion.speed * .15 + .01)

    def test_animation_speed_is_frame_rate_independent(self):
        a, b = self.make(), self.make(); a.wander(); b.wander()
        for i in range(25): a.step(.04, i * .04)
        for i in range(50): b.step(.02, i * .02)
        self.assertAlmostEqual(a.x, b.x, places=5)

    def test_narrow_screen_does_not_generate_invalid_target(self):
        motion = PetMotion(0, 0, 220, 320, Bounds(0, 0, 200, 300))
        motion.wander(); motion.step(.1, 1)
        self.assertEqual((motion.x, motion.y), (0, 0))

    def test_area_removal_selects_nearest_remaining_monitor(self):
        self.assertEqual(nearest_area(-1200, 50, [Bounds(0, 0, 1280, 960)]), Bounds(0, 0, 1280, 960))


if __name__ == '__main__': unittest.main()
