"""Synthetic tests for the export guard; no real secrets or user data."""
import importlib.util,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('release_check',Path(__file__).parent/'tools/check_release.py')
guard=importlib.util.module_from_spec(spec);spec.loader.exec_module(guard)
class PrivacyGuard(unittest.TestCase):
 def test_private_paths_are_blocked(self):
  for p in ['config.json','config.json.bak','data/app.db','backup.pem','.env.local','data/mobile-link/state.json']:
   self.assertTrue(guard.scan(p,b'{}'),p)
 def test_generated_provider_key_is_blocked(self):
  value=('sk'+'-'+'a1B2c3D4'*6).encode()
  findings=guard.scan('app/example.py',value)
  self.assertIn('provider_key',[f['category'] for f in findings])
  self.assertNotIn(value.decode(),str(findings))
 def test_private_key_marker_is_blocked(self):
  value=('-----BEGIN '+'PRIVATE KEY-----').encode()
  self.assertTrue(guard.scan('app/example.py',value))
 def test_safe_examples_pass(self):
  for p,raw in [('config.example.json',b'{"llm":{"api_key":""}}'),('README.md',b'Offline project code')]:
   self.assertEqual(guard.scan(p,raw),[])
 def test_unreviewed_binary_and_personal_directory_are_blocked(self):
  self.assertTrue(guard.scan('private.bin',b'anything'))
  path='C:'+'/'+'Users'+'/'+'RealPerson'+'/notes'
  self.assertTrue(guard.scan('README.md',path.encode()))
 def test_public_defaults_keep_proactive_and_weather_off(self):
  from app.config import DEFAULTS
  self.assertFalse(DEFAULTS['proactive']['enabled'])
  self.assertFalse(DEFAULTS['proactive']['voice_on_proactive'])
  self.assertFalse(DEFAULTS['emotion']['weather'])
 def test_no_automatic_publication_scripts(self):
  root=Path(__file__).parent
  self.assertFalse((root/'.github/workflows').exists())
  self.assertFalse((root/'config.json').exists())
  self.assertFalse((root/'web/mobile/connection-qr.png').exists())
if __name__=='__main__':unittest.main()
