"""可乐的可见桌面伴侣与后台守护。只写自己的 desktop-companion 目录。"""
from __future__ import annotations

import argparse
import base64
import ctypes
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import queue
import random
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parent
from app.runtime_paths import configure_cli
configure_cli()
import importlib
import app.runtime_paths as runtime_paths
importlib.reload(runtime_paths)
from app.config import CONFIG
from app.process_runtime import server_command,desktop_command
PATHS = runtime_paths.PATHS
SPACE = PATHS.data / 'desktop-companion'
STARTUP_NAME = 'Kele Desktop Companion.lnk' if not PATHS.managed else 'Kele-'+PATHS.profile_id+'-'+PATHS.instance_id[:8]+' Desktop Companion.lnk'
APP_ID = 'kele-desktop-companion-v1'
FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def atomic_json(path: Path, value):
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return default


def python_executable(windowless=False):
    candidate = Path(sys.executable).with_name('pythonw.exe' if windowless else 'python.exe')
    return str(candidate if candidate.exists() else Path(sys.executable))


def startup_path():
    # FOLDERID_Startup: respects redirected/localized Windows profiles.
    import ctypes.wintypes as wt
    class GUID(ctypes.Structure):
        _fields_ = [('Data1', wt.DWORD), ('Data2', wt.WORD), ('Data3', wt.WORD), ('Data4', ctypes.c_ubyte * 8)]
    guid = GUID.from_buffer_copy(uuid.UUID('B97D20BB-F46A-4C97-BA10-5E3608430854').bytes_le)
    pointer = ctypes.c_wchar_p()
    result = ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(pointer))
    if result:
        raise OSError('无法读取当前用户的启动文件夹')
    try:
        return Path(pointer.value) / STARTUP_NAME
    finally:
        ctypes.windll.ole32.CoTaskMemFree(ctypes.cast(pointer, ctypes.c_void_p))


def set_autostart(enabled: bool):
    path = startup_path()
    if not enabled:
        if path.exists():
            # Only remove the shortcut created by this feature.
            path.unlink()
        return
    def quote(value):
        return "'" + str(value).replace("'", "''") + "'"
    command = (
        "$ErrorActionPreference='Stop'; $s=New-Object -ComObject WScript.Shell; "
        f'$l=$s.CreateShortcut({quote(path)}); '
        f'$l.TargetPath={quote(python_executable(True))}; '
        f'$l.Arguments={quote(subprocess.list2cmdline(desktop_command("--startup")[1:] + (["--profile",PATHS.profile_id,"--data-home",str(PATHS.directory.parent.parent)] if PATHS.managed else [])))}; '
        f'$l.WorkingDirectory={quote(ROOT)}; $l.WindowStyle=7; '
        "$l.Description='可乐桌面陪伴：登录后自动出现，托盘中可退出'; "
        f'$l.IconLocation={quote(str(PATHS.data / "icons/kola.ico") + ",0")}; $l.Save()'
    )
    encoded = base64.b64encode(command.encode('utf-16-le')).decode('ascii')
    subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
                   check=True, timeout=20, creationflags=FLAGS, capture_output=True)


def signal_resident(command):
    SPACE.mkdir(parents=True, exist_ok=True)
    atomic_json(SPACE / 'command.json', {'command': command, 'nonce': uuid.uuid4().hex, 'at': time.time()})


class InstanceLock:
    def __enter__(self):
        import msvcrt
        SPACE.mkdir(parents=True, exist_ok=True)
        self.file = (SPACE / 'instance.lock').open('a+b')
        if not self.file.tell():
            self.file.write(b'0'); self.file.flush()
        self.file.seek(0)
        try:
            msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            self.file.close()
            self.file = None
        return self.file is not None

    def __exit__(self, *_):
        if self.file:
            import msvcrt
            self.file.seek(0)
            msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
            self.file.close()


class Companion:
    def __init__(self, show_chat=False, show_center=False):
        import tkinter as tk
        from PIL import Image, ImageTk
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.lifecycle_lock = threading.Lock()
        self.child = None
        self.data_path = PATHS.data
        self.chat_pending = False
        self.server_state = '正在连接可乐…'
        self.port = int(CONFIG.get('server','port',PATHS.port) if PATHS.managed else read_json(ROOT / 'launch.json', {}).get('port', 8722))
        self.preferences = read_json(SPACE / 'preferences.json', {'topmost': True, 'show_on_login': True})
        self.visible = True
        self.last_command = None
        self.closing = False
        self.tick = 0
        self.blink_until = 0
        self.next_blink = time.monotonic() + 4
        self.ui = tk.Tk()
        self.ui.report_callback_exception = lambda kind, error, trace: logging.error('桌面回调失败', exc_info=(kind,error,trace))
        self.ui.title('可乐 · 后台')
        self.ui.withdraw()
        self.status = tk.Label(self.ui, text=self.server_state)
        from desktop_pet import DesktopPet
        self.pet = DesktopPet(self, ROOT, self.preferences)
        self.next_status_write = 0
        self.next_command_read = 0
        self.make_tray()
        threading.Thread(target=self.watch_server, name='kele-service-watch', daemon=True).start()
        self.ui.after(200, self.pump)
        if not self.preferences.get('show_on_login', True) and not show_chat:
            self.hide()
        if show_chat:
            self.ui.after(900, self.open_chat)
        if show_center:
            self.ui.after(300, self.pet.control_center)

    def make_tray(self):
        import pystray
        from PIL import Image
        menu = pystray.Menu(
            pystray.MenuItem('显示可乐', lambda *_: self.events.put(('show', None)), default=True),
            pystray.MenuItem('可乐控制中心', lambda *_: self.events.put(('center', None))),
            pystray.MenuItem('出来散步', lambda *_: self.events.put(('wander', None))),
            pystray.MenuItem('坐一会儿', lambda *_: self.events.put(('rest', None))),
            pystray.MenuItem('专注陪伴 25 分钟', lambda *_: self.events.put(('focus', None))),
            pystray.MenuItem('回到角落', lambda *_: self.events.put(('home', None))),
            pystray.MenuItem('全部旧工具', lambda *_: self.events.put(('toolbox', None))),
            pystray.MenuItem('打开聊天', lambda *_: self.events.put(('chat', None))),
            pystray.MenuItem('视频通话', lambda *_: self.events.put(('video', None))),
            pystray.MenuItem('收起桌面形象', lambda *_: self.events.put(('hide', None))),
            pystray.MenuItem('形象置顶', lambda *_: self.events.put(('topmost', None)), checked=lambda _: bool(self.preferences.get('topmost', True))),
            pystray.MenuItem('登录 Windows 后自动启动', lambda *_: self.events.put(('autostart', None)), checked=lambda _: startup_path().exists()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem('退出可乐（包括后台）', lambda *_: self.events.put(('exit', None))),
        )
        icon_path=PATHS.data / 'icons/kola.ico'
        if icon_path.is_file():icon=Image.open(icon_path)
        else:
            from PIL import ImageDraw
            icon=Image.new('RGBA',(64,64));draw=ImageDraw.Draw(icon);draw.ellipse((2,2,62,62),fill='#b37d91');draw.text((28,25),'K',fill='white')
        self.tray = pystray.Icon(APP_ID, icon, '可乐 · 桌面陪伴', menu)
        threading.Thread(target=self.tray.run, name='kele-tray', daemon=True).start()

    def save_preferences(self):
        atomic_json(SPACE / 'preferences.json', self.preferences)

    def show(self):
        self.visible = True; self.pet.show()

    def hide(self):
        self.visible = False; self.pet.hide()

    def open_chat(self):
        if self.chat_pending:
            return
        self.chat_pending = True
        self.status.configure(text='正在准备聊天窗口…')
        def ready():
            for _ in range(30):
                if self.stop.is_set(): return
                if self.health(): self.events.put(('chat-ready', None)); return
                if self.stop.wait(1): return
            self.events.put(('chat-timeout', None))
        threading.Thread(target=ready, name='kele-open-chat', daemon=True).start()

    def open_video_call(self):
        self.open_call_pending = True
        self.open_chat()

    def launch_chat_window(self):
        self.chat_pending = False
        url = f'http://127.0.0.1:{self.port}/'
        if getattr(self, 'open_call_pending', False):
            url += '?call=1'
            self.open_call_pending = False
        # App mode keeps the existing browser profile, including its local draft.
        edge = Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')) / 'Microsoft/Edge/Application/msedge.exe'
        browser = read_json(ROOT / 'launch.json', {}).get('browser', '')
        try:
            if browser and Path(browser).is_file():
                subprocess.Popen([browser, url], creationflags=FLAGS)
            elif edge.is_file():
                subprocess.Popen([str(edge), '--app=' + url], creationflags=FLAGS)
            else:
                os.startfile(url)
        except OSError:
            logging.exception('打开聊天失败')
            self.status.configure(text='暂时打不开聊天，请从原快捷方式打开')

    def health(self):
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{self.port}/api/health', timeout=3) as response:
                value = json.load(response)
            return value.get('ok') is True and value.get('managed') is True and (not PATHS.managed or value.get('profile',{}).get('instance_id')==PATHS.instance_id)
        except (OSError, ValueError):
            return False

    def port_occupied(self):
        try:
            with socket.create_connection(('127.0.0.1', self.port), timeout=1):
                return True
        except OSError:
            return False

    def watch_server(self):
        failures = 0
        last_spawn = 0
        while not self.stop.is_set():
            if not PATHS.managed:self.port = int(read_json(ROOT / 'launch.json', {}).get('port', self.port))
            if self.health():
                failures = 0
                self.events.put(('status', '在这里，陪你慢慢过日常。'))
            else:
                failures += 1
                self.events.put(('status', '正在连接可乐…'))
                if not self.port_occupied() and (self.child is None or self.child.poll() is not None) and time.monotonic() - last_spawn >= 30:
                    with self.lifecycle_lock:
                        if self.stop.is_set():
                            break
                        logging.info('启动可乐服务，端口 %s', self.port)
                        try:
                            self.child = subprocess.Popen(server_command('--host','127.0.0.1','--port',str(self.port),'--log',root=ROOT),
                                                          cwd=str(ROOT), creationflags=FLAGS)
                        except OSError:
                            logging.exception('启动服务失败')
                    last_spawn = time.monotonic()
                if failures >= 3:
                    self.events.put(('status', '连接还没恢复；原聊天与记忆仍保留。'))
            self.write_status()
            self.stop.wait(10)

    def write_status(self):
        atomic_json(SPACE / 'status.json', {'app': APP_ID, 'pid': os.getpid(), 'port': self.port,
                    'visible': self.visible, 'running': not self.stop.is_set(), 'updated_at': time.time(),
                    'service_pid': self.child.pid if self.child and self.child.poll() is None else None,
                    'pet': self.pet.public_state.copy() if hasattr(self, 'pet') else {}})

    def pump(self):
        """A failed desktop callback must not disable commands and maintenance reloads."""
        if self.closing:
            return
        failed = False
        try:
            self._pump()
        except Exception:
            failed = True
            logging.exception('桌面更新失败，将继续处理后续操作')
        finally:
            if not self.closing:
                self.ui.after(500 if failed else 22 if self.visible else 200, self.pump)

    def _pump(self):
        command = {}
        if time.monotonic() >= self.next_command_read:
            command = read_json(SPACE / 'command.json', {})
            self.next_command_read = time.monotonic() + .2
        nonce = command.get('nonce')
        if nonce and nonce != self.last_command:
            self.last_command = nonce
            if time.time() - command.get('at', 0) < 30:
                self.events.put(({'stop': 'exit', 'show-chat': 'chat'}.get(command.get('command'), command.get('command')), None))
        for _ in range(50):
            try:
                action, value = self.events.get_nowait()
            except queue.Empty:
                break
            if action == 'show': self.show()
            elif action == 'hide': self.hide()
            elif action == 'chat': self.show(); self.open_chat()
            elif action == 'video': self.open_video_call()
            elif action == 'chat-ready': self.launch_chat_window()
            elif action == 'chat-timeout':
                self.chat_pending = False; self.status.configure(text='聊天连接还没准备好，稍后再试一下。')
            elif action == 'status': self.server_state = value; self.status.configure(text=value)
            elif action == 'topmost':
                self.preferences['topmost'] = not self.preferences.get('topmost', True)
                self.pet.window.attributes('-topmost', self.preferences['topmost']); self.save_preferences()
            elif action == 'autostart':
                try:
                    set_autostart(not startup_path().exists())
                    self.tray.update_menu()
                except Exception:
                    logging.exception('更改自动启动失败'); self.status.configure(text='自动启动设置未成功，请查看日志')
            elif action == 'center': self.pet.control_center()
            elif action == 'wander': self.show(); self.pet.wander()
            elif action == 'rest': self.pet.rest()
            elif action == 'focus': self.pet.focus()
            elif action == 'home': self.show(); self.pet.home()
            elif action == 'toolbox': self.pet.open_toolbox()
            elif action in ('size-small', 'size-medium', 'size-large'): self.pet.resize(action[5:])
            elif action.startswith('gesture-'): self.show(); self.pet.perform(action[8:])
            elif action == 'resize-pet':
                from desktop_pet import DesktopPet
                previous = self.pet
                center_open = bool(previous.center and previous.center.winfo_exists() and previous.center.winfo_viewable())
                focus_until = previous.motion.focus_until
                previous.preferences['pet_size'] = self.preferences.get('pet_size', 'medium')
                replacement = DesktopPet(self, ROOT, self.preferences)
                self.pet = replacement
                previous.window.destroy()
                previous.sprites.close()
                if previous.center and previous.center.winfo_exists(): previous.center.destroy()
                self.pet.motion.focus_until = focus_until
                if not self.visible: self.pet.hide()
                if center_open: self.pet.control_center()
            elif action == 'exit': self.shutdown(); return
            elif action == 'detach': self.detach(); return
        self.pet.tick()
        if time.monotonic() >= self.next_status_write:
            self.write_status(); self.next_status_write = time.monotonic() + 1

    def shutdown(self):
        self.closing = True
        with self.lifecycle_lock:
            self.stop.set()  # Set this before shutdown so the guard cannot restart the service.
        self.hide()
        def finish():
            try:
                if self.health():
                    request = urllib.request.Request(f'http://127.0.0.1:{self.port}/api/shutdown', data=b'{}', headers={'Content-Type': 'application/json'}, method='POST')
                    with urllib.request.urlopen(request, timeout=5) as response: response.read()
                if self.child:
                    try: self.child.wait(timeout=8)
                    except subprocess.TimeoutExpired: self.child.terminate()
            except Exception:
                logging.exception('退出服务时遇到问题')
            self.write_status()
            self.tray.stop()
        worker = threading.Thread(target=finish, name='kele-exit', daemon=True); worker.start()
        def wait_close():
            if worker.is_alive(): self.ui.after(100, wait_close)
            else: self.ui.destroy()
        self.ui.after(100, wait_close)

    def detach(self):
        """Maintenance/UI reload only: preserve the already-running server."""
        self.closing = True
        with self.lifecycle_lock:
            self.stop.set()
        self.hide()
        self.write_status()
        self.tray.stop()
        self.ui.destroy()

    def run(self):
        self.ui.mainloop()


def main():
    # Tk coordinates and native screen coordinates must agree at 125/150% scaling.
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass
    parser = argparse.ArgumentParser(description='可乐桌面伴侣与后台常驻')
    parser.add_argument('--profile')
    parser.add_argument('--data-home')
    parser.add_argument('--startup', action='store_true')
    parser.add_argument('--show-chat', action='store_true')
    parser.add_argument('--control-center', action='store_true')
    parser.add_argument('--action', choices=['show', 'hide', 'wander', 'rest', 'home', 'focus', 'center', 'video'])
    parser.add_argument('--size', choices=['small', 'medium', 'large'])
    from pet_animation import GESTURES
    parser.add_argument('--gesture', choices=GESTURES)
    parser.add_argument('--stop', action='store_true')
    parser.add_argument('--detach', action='store_true', help='仅退出桌面进程，保留已有服务，用于维护')
    parser.add_argument('--install-autostart', action='store_true')
    parser.add_argument('--remove-autostart', action='store_true')
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    SPACE.mkdir(parents=True, exist_ok=True)
    if args.install_autostart or args.remove_autostart:
        set_autostart(args.install_autostart)
        print(json.dumps({'autostart': startup_path().exists()}, ensure_ascii=False)); return
    if args.check:
        print(json.dumps({'autostart': startup_path().exists(), 'status': read_json(SPACE / 'status.json', {})}, ensure_ascii=False)); return
    if args.stop:
        signal_resident('stop'); return
    if args.detach:
        signal_resident('detach'); return
    if args.action:
        signal_resident(args.action); return
    if args.size:
        signal_resident('size-' + args.size); return
    if args.gesture:
        signal_resident('gesture-' + args.gesture); return
    handler = RotatingFileHandler(SPACE / 'resident.log', maxBytes=500_000, backupCount=2, encoding='utf-8')
    logging.basicConfig(level=logging.INFO, handlers=[handler], format='%(asctime)s %(levelname)s %(message)s')
    with InstanceLock() as acquired:
        if not acquired:
            if not args.startup: signal_resident('center' if args.control_center else 'show-chat' if args.show_chat else 'show')
            return
        # Ignore stale commands from a previous run, including its explicit stop.
        command = read_json(SPACE / 'command.json', {})
        try:
            app = Companion(show_chat=args.show_chat, show_center=args.control_center)
            app.last_command = command.get('nonce')
            logging.info('桌面伴侣启动，PID %s', os.getpid())
            app.run()
        except Exception:
            logging.exception('桌面伴侣遇到错误'); raise


if __name__ == '__main__':
    main()
