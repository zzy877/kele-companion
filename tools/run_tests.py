"""Run regression tests in a disposable profile with no inherited model credentials."""
from pathlib import Path
import os,subprocess,sys,tempfile

def main():
    env=dict(os.environ)
    for key in tuple(env):
        if key.startswith(('KELE_','DSH_AGF_','OPENAI_','DEEPSEEK_')):env.pop(key)
    with tempfile.TemporaryDirectory(prefix='kele-tests-') as home:
        env.update(KELE_HOME=home,KELE_PROFILE='test',PYTHONDONTWRITEBYTECODE='1')
        arguments=sys.argv[1:] or ['discover','-v']
        result=subprocess.run([sys.executable,'-B','-X','utf8','-m','unittest',*arguments],
                              cwd=Path(__file__).resolve().parent.parent,env=env)
        return result.returncode

if __name__=='__main__':raise SystemExit(main())
