"""Windows application entry. The same bundle has a GUI and a console worker host."""
from __future__ import annotations
import argparse,io,os,runpy,sys
from pathlib import Path

def dispatch(argv):
    if argv and argv[0]=='--server':
        sys.argv=['run.py',*argv[1:]]
        runpy.run_module('run',run_name='__main__');return True
    if argv and argv[0]=='--worker':
        from app.process_runtime import WORKERS
        if len(argv)<2 or argv[1] not in WORKERS:raise ValueError('无效的后台任务')
        sys.argv=[argv[1],*argv[2:]]
        runpy.run_module(argv[1],run_name='__main__');return True
    if argv and argv[0]=='--desktop':
        sys.argv=['desktop_companion.py',*argv[1:]]
        runpy.run_module('desktop_companion',run_name='__main__');return True
    return False

def main():
    # multiprocessing uses the frozen executable for its own worker bootstrap.
    import multiprocessing
    multiprocessing.freeze_support()
    for stream in (sys.stdin,sys.stdout,sys.stderr):
        if stream is not None and hasattr(stream,'reconfigure'):stream.reconfigure(encoding='utf-8',errors='replace')
    argv=sys.argv[1:]
    if dispatch(argv):return 0
    if Path(sys.executable).stem.casefold()=='keleworker':raise ValueError('后台组件应由可乐主程序启动')
    parser=argparse.ArgumentParser(description='可乐 Windows App')
    parser.add_argument('--profile',default=os.environ.get('KELE_PROFILE','default'))
    parser.add_argument('--data-home')
    parser.add_argument('--port',type=int)
    parser.add_argument('--startup',action='store_true')
    parser.add_argument('--version',action='store_true')
    parser.add_argument('--smoke-report',help=argparse.SUPPRESS)
    parser.add_argument('--smoke-ui',action='store_true',help=argparse.SUPPRESS)
    parser.add_argument('--smoke-reuse',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.version:
        if sys.stdout:print('Kele Companion 0.2.0')
        return 0
    os.environ['KELE_PROFILE']=args.profile
    if args.data_home:os.environ['KELE_HOME']=args.data_home
    from app.windows_shell import run_app
    return run_app(args)

if __name__=='__main__':
    try:raise SystemExit(main())
    except SystemExit:raise
    except Exception as exc:
        # Do not copy user prompts, credentials, environment or config into errors.
        if sys.stderr:print(type(exc).__name__+': '+str(exc),file=sys.stderr)
        if '--smoke-report' in sys.argv:
            import json
            target=Path(sys.argv[sys.argv.index('--smoke-report')+1])
            target.write_text(json.dumps({'passed':False,'error':type(exc).__name__,'message':str(exc)[:500]},ensure_ascii=False),encoding='utf-8')
        elif Path(sys.executable).stem.casefold()!='keleworker':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,'可乐暂时没有启动成功：\n'+str(exc)[:500]+
                '\n\n请确认安装完整，并已安装 Microsoft Edge WebView2 Runtime。','可乐',0x10)
        raise SystemExit(1)
