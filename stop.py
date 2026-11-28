"""Stop only the selected profile; an occupied unrelated port is never touched."""
import argparse,importlib,json,subprocess,sys,time,urllib.request
from pathlib import Path

def main():
    parser=argparse.ArgumentParser(description='退出当前个人档案，保留聊天和记忆')
    parser.add_argument('--profile');parser.add_argument('--data-home');parser.add_argument('--port',type=int)
    args=parser.parse_args()
    from app.runtime_paths import configure_cli
    configure_cli()
    import app.runtime_paths as paths
    importlib.reload(paths)
    from app.config import CONFIG
    directory=paths.PATHS.data/'desktop-companion'
    try:status=json.loads((directory/'status.json').read_text(encoding='utf-8'))
    except (ValueError,OSError):status={}
    port=args.port or status.get('port') or CONFIG.get('server','port',paths.PATHS.port)
    from desktop_companion import signal_resident
    if directory.is_dir():signal_resident('stop')
    address=f'http://127.0.0.1:{int(port)}'
    try:
        with urllib.request.urlopen(address+'/api/health',timeout=2) as response:health=json.load(response)
        if health.get('profile',{}).get('instance_id')!=paths.PATHS.instance_id:
            print('该端口不属于当前档案，没有执行停止。');return 1
        request=urllib.request.Request(address+'/api/shutdown',data=b'{}',headers={'Content-Type':'application/json'})
        with urllib.request.urlopen(request,timeout=4) as response:response.read()
    except OSError:pass
    print('已请求退出当前档案，聊天和记忆保留。');return 0

if __name__=='__main__':raise SystemExit(main())
