"""Windows packaging boundaries; no real credentials, devices or private profiles."""
import io,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from app import process_runtime as process
from app.windows_shell import same_origin,ServerProcess
import kele_app

class FrozenWorkers(unittest.TestCase):
    def test_source_worker_uses_module_not_shell(self):
        with patch.object(process,'frozen',return_value=False):
            self.assertEqual(process.worker_command('app.math_solver','--worker'),
                             [sys.executable,'-X','utf8','-m','app.math_solver','--worker'])
    def test_packaged_worker_uses_sibling_executable(self):
        with patch.object(process,'frozen',return_value=True),patch.object(process,'worker_executable',return_value='KeleWorker.exe'):
            self.assertEqual(process.worker_command('app.file_analysis','--worker'),['KeleWorker.exe','--worker','app.file_analysis','--worker'])
            self.assertEqual(process.server_command('--port',19999),['KeleWorker.exe','--server','--port','19999'])
    def test_arbitrary_worker_module_is_rejected(self):
        for module in ('os','subprocess','app.config','../other'):
            with self.assertRaises(ValueError):process.worker_command(module)
        with self.assertRaises(ValueError):kele_app.dispatch(['--worker','os'])
    def test_dispatch_preserves_worker_arguments(self):
        with patch.object(kele_app.runpy,'run_module') as run,patch.object(sys,'argv',[]):
            self.assertTrue(kele_app.dispatch(['--worker','app.math_solver','--worker']))
            run.assert_called_once_with('app.math_solver',run_name='__main__')
            self.assertEqual(sys.argv,['app.math_solver','--worker'])

class ShellBoundaries(unittest.TestCase):
    def test_navigation_is_confined_to_exact_local_origin(self):
        base='http://127.0.0.1:19999'
        self.assertTrue(same_origin(base+'/index.html?x=1',base))
        for url in ('https://example.invalid','file:///config.json','http://localhost:19999/',
                    'http://127.0.0.1:20000/','http://user@127.0.0.1:19999/',None):
            self.assertFalse(same_origin(url,base))
    def test_attached_service_is_never_shutdown(self):
        service=ServerProcess(19999)
        with patch('app.windows_shell.HTTP.open') as request:service.close();request.assert_not_called()
    def test_other_profile_is_refused_before_attach(self):
        response=Mock();response.__enter__=Mock(return_value=io.StringIO(json.dumps({'ok':True,'profile':{'instance_id':'other'}})));response.__exit__=Mock()
        with patch('app.windows_shell.HTTP.open',return_value=response):
            with self.assertRaises(ValueError):ServerProcess(19999).health()
    def test_invalid_port_is_rejected(self):
        for port in (80,65536):
            with self.assertRaises(ValueError):ServerProcess(port)
    def test_installer_never_contains_private_profile_uninstall_rules(self):
        root=Path(__file__).resolve().parent
        source=(root/'packaging/windows-installer.iss').read_text(encoding='utf-8')
        self.assertNotIn('[UninstallDelete]',source)
        self.assertIn('PrivilegesRequired=lowest',source)
        self.assertIn('AppMutex=KeleCompanionAppRunning',source)

if __name__=='__main__':unittest.main()
