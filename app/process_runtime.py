"""Fixed child-process entry points for source installs and frozen Windows apps."""
from pathlib import Path
import sys

WORKERS=frozenset({'app.file_analysis','app.math_solver','app.window_reader',
                   'app.camera_worker','app.browser_guard','record_and_recognize'})

def frozen():return bool(getattr(sys,'frozen',False))

def worker_executable():
    path=Path(sys.executable).with_name('KeleWorker.exe')
    if not path.is_file():raise RuntimeError('后台组件 KeleWorker.exe 缺失，请重新安装完整的可乐应用')
    return str(path)

def worker_command(module,*arguments):
    if module not in WORKERS:raise ValueError('不允许启动这个后台模块')
    if frozen():return [worker_executable(),'--worker',module,*map(str,arguments)]
    return [sys.executable,'-X','utf8','-m',module,*map(str,arguments)]

def server_command(*arguments,root=None):
    if frozen():return [worker_executable(),'--server',*map(str,arguments)]
    return [sys.executable,str((Path(root) if root else Path(__file__).resolve().parent.parent)/'run.py'),*map(str,arguments)]

def desktop_command(*arguments):
    if frozen():return [str(Path(sys.executable).with_name('Kele.exe')),'--desktop',*map(str,arguments)]
    return [sys.executable,str(Path(__file__).resolve().parent.parent/'desktop_companion.py'),*map(str,arguments)]
