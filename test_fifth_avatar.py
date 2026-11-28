import json,random,unittest
from pathlib import Path
from PIL import Image
from pet_animation import PetAnimator,SpriteBank,GESTURES,GESTURE_LABELS
ROOT=Path(__file__).parent/'web/pet-motion-v4'
class AvatarTraining(unittest.TestCase):
 def test_new_desktop_actions_are_complete_and_transparent(self):
  m=json.loads((ROOT/'manifest.json').read_text(encoding='utf-8'))
  for name in ['greet','settle']:
   self.assertIn(name,GESTURES);self.assertIn(name,GESTURE_LABELS)
   with Image.open(ROOT/(name+'.png')) as img:
    self.assertEqual(img.mode,'RGBA');self.assertEqual(img.width,m['width']*m['columns']);self.assertGreaterEqual(img.height,m['height']*((m['clips'][name]['frames']+7)//8))
    self.assertEqual(img.getpixel((0,0))[3],0)
 def test_new_actions_return_to_idle_without_moving(self):
  m=json.loads((ROOT/'manifest.json').read_text(encoding='utf-8'))
  for name in ['greet','settle']:
   a=PetAnimator(m['clips'],random.Random(1));a.request(name);a.update(.05,'resting');self.assertEqual(a.clip,name);self.assertFalse(a.can_move)
   for _ in range(150):a.update(.05,'resting')
   self.assertEqual(a.last_gesture,name)
 def test_sprite_cache_can_read_first_middle_last(self):
  bank=SpriteBank(ROOT,1,tk_images=False)
  try:
   for name in ['greet','settle']:
    clip=bank.manifest['clips'][name]
    for i in [0,clip['frames']//2,clip['frames']-1]:
     frame=bank.get(name,i);self.assertTrue(frame.getbbox());self.assertLessEqual(frame.width,196);self.assertLessEqual(frame.height,273)
  finally:bank.close()
