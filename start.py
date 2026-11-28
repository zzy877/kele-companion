"""Friendly local launcher. Installs nothing and never opens another profile's service."""
from __future__ import annotations
import argparse,json,os,subprocess,sys,time,urllib.request,webbrowser
from pathlib import Path

def main():
    parser=argparse.ArgumentParser(description='启动你自己的可乐')
    parser.add_argument('--profile',default='default',help='独立档案名；小写字母、数字或短横线')
    parser.add_argument('--data-home',help='可选的个人数据根目录')
    parser.add_argument('--port',type=int,help='可选端口；默认按档案自动分配')
    parser.add_argument('--no-browser',action='store_true')
    args=parser.parse_args()
    os.environ['KELE_PROFILE']=args.profile
    if args.data_home:os.environ['KELE_HOME']=args.data_home
    from app.runtime_paths import PATHS
    from app.config import CONFIG
    port=args.port or int(CONFIG.get('server','port',PATHS.port))
    if not 1024<=port<=65535:parser.error('端口范围为 1024–65535')
    base=f'http://127.0.0.1:{port}'
    def ready():
        try:
            with urllib.request.urlopen(base+'/api/health',timeout=1) as response:value=json.load(response)
            if value.get('profile',{}).get('instance_id')!=PATHS.instance_id:raise RuntimeError('该端口是另一个档案，请用 --port 指定其他端口。')
            return value.get('ok') is True
        except OSError:return False
    if not ready():
        program=Path(__file__).resolve().parent/'run.py'
        from app.process_runtime import server_command
        command=server_command('--profile',args.profile,'--port',str(port))
        if args.data_home:command+=['--data-home',args.data_home]
        child=subprocess.Popen(command,cwd=program.parent)
        deadline=time.monotonic()+25
        while time.monotonic()<deadline and child.poll() is None:
            if ready():break
            time.sleep(.3)
        else:raise RuntimeError('启动未完成，请查看上面的错误。可先安装 requirements.txt 中的依赖。')
    print('你的可乐已经准备好：'+base)
    if not args.no_browser:webbrowser.open(base)
    return 0

if __name__=='__main__':
    try:raise SystemExit(main())
    except (ValueError,RuntimeError) as exc:print(str(exc));raise SystemExit(1)
