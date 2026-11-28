"""后台生命周期测试：使用临时目录和替身，不启动正式服务。"""
import json
from pathlib import Path
import queue
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import desktop_companion as desktop


class ResidentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.patches = [patch.object(desktop, 'ROOT', self.root), patch.object(desktop, 'SPACE', self.root / 'own-space')]
        for item in self.patches: item.start()

    def tearDown(self):
        for item in reversed(self.patches): item.stop()
        self.temp.cleanup()

    def test_atomic_files_and_unicode(self):
        path = self.root / 'settings.json'
        desktop.atomic_json(path, {'name': '可乐'})
        self.assertEqual(desktop.read_json(path, None), {'name': '可乐'})
        self.assertEqual(list(self.root.glob('*.tmp')), [])

    def test_invalid_json_keeps_default(self):
        path = self.root / 'settings.json'; path.write_text('{', encoding='utf-8')
        self.assertEqual(desktop.read_json(path, {'ok': True}), {'ok': True})

    def test_only_one_resident_lock(self):
        with desktop.InstanceLock() as first:
            self.assertTrue(first)
            with desktop.InstanceLock() as second:
                self.assertFalse(second)
        with desktop.InstanceLock() as after_release:
            self.assertTrue(after_release)

    def test_command_is_in_own_space(self):
        desktop.signal_resident('show')
        value = desktop.read_json(self.root / 'own-space/command.json', {})
        self.assertEqual(value['command'], 'show')
        self.assertTrue(value['nonce'])
        self.assertFalse((self.root / 'config.json').exists())

    def guard(self, healthy, occupied, child=None, already_stopped=False):
        companion = desktop.Companion.__new__(desktop.Companion)
        companion.stop = threading.Event()
        companion.lifecycle_lock = threading.Lock()
        companion.events = queue.Queue()
        companion.child = child
        companion.port = 8799
        companion.health = Mock(return_value=healthy)
        companion.port_occupied = Mock(return_value=occupied)
        companion.write_status = Mock()
        original_wait = companion.stop.wait
        def single_iteration(_): companion.stop.set(); return True
        companion.stop.wait = single_iteration
        if already_stopped: companion.stop.set()
        with patch.object(desktop.subprocess, 'Popen') as spawn:
            companion.watch_server()
            args = spawn.call_args
        companion.stop.wait = original_wait
        return companion, args

    def test_healthy_service_is_reused(self):
        companion, args = self.guard(True, True)
        self.assertIsNone(args)
        self.assertEqual(companion.events.get()[0], 'status')

    def test_occupied_port_never_spawns_duplicate(self):
        _, args = self.guard(False, True)
        self.assertIsNone(args)

    def test_missing_service_starts_loopback_absolute_entry(self):
        _, args = self.guard(False, False)
        self.assertIsNotNone(args)
        command = args.args[0]
        self.assertIn(str(self.root / 'run.py'), command)
        self.assertIn('127.0.0.1', command)
        self.assertEqual(args.kwargs['cwd'], str(self.root))
        self.assertFalse((self.root / 'config.json').exists())

    def test_live_child_is_not_started_twice(self):
        child = Mock(); child.poll.return_value = None
        _, args = self.guard(False, False, child)
        self.assertIsNone(args)

    def test_explicit_stop_prevents_resurrection(self):
        companion, args = self.guard(False, False, already_stopped=True)
        self.assertIsNone(args)
        companion.health.assert_not_called()

    def test_health_requires_managed_marker(self):
        companion = desktop.Companion.__new__(desktop.Companion); companion.port = 8799
        import io
        for data, expected in [({'ok': True}, False), ({'ok': True, 'managed': True}, not desktop.PATHS.managed),
                               ({'ok':True,'managed':True,'profile':{'instance_id':desktop.PATHS.instance_id}},True),
                               ({'ok':True,'managed':True,'profile':{'instance_id':'another-instance'}},not desktop.PATHS.managed)]:
            with patch.object(desktop.urllib.request, 'urlopen', return_value=io.BytesIO(json.dumps(data).encode())):
                self.assertEqual(companion.health(), expected)

    def test_render_failure_does_not_disable_future_commands(self):
        companion = desktop.Companion.__new__(desktop.Companion)
        companion.closing = False; companion.visible = True; companion.ui = Mock()
        companion._pump = Mock(side_effect=RuntimeError('render failed'))
        with self.assertLogs(level='ERROR'):
            companion.pump()
        companion.ui.after.assert_called_once()
        self.assertIs(companion.ui.after.call_args.args[1].__self__, companion)
        companion._pump.side_effect = None
        companion.pump()
        self.assertEqual(companion._pump.call_count,2)

    def test_exit_does_not_schedule_another_pump(self):
        companion = desktop.Companion.__new__(desktop.Companion)
        companion.closing = True; companion.ui = Mock()
        companion.pump()
        companion.ui.after.assert_not_called()


if __name__ == '__main__': unittest.main()
