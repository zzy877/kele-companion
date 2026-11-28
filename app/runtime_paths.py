"""Select one local profile before importing stateful modules. No data migrations."""
from __future__ import annotations
import argparse,hashlib,os,re,sys
from dataclasses import dataclass
from pathlib import Path

CODE_ROOT=Path(__file__).resolve().parent.parent

def configure_cli(argv=None):
    parser=argparse.ArgumentParser(add_help=False)
    parser.add_argument('--profile');parser.add_argument('--data-home')
    args,_=parser.parse_known_args(sys.argv[1:] if argv is None else argv)
    if args.profile is not None:os.environ['KELE_PROFILE']=args.profile
    if args.data_home is not None:os.environ['KELE_HOME']=args.data_home

@dataclass(frozen=True)
class Paths:
    directory:Path
    profile_id:str
    managed:bool
    @property
    def data(self):return self.directory/'data'
    @property
    def config(self):return self.directory/'config.json'
    @property
    def instance_id(self):
        return hashlib.sha256(os.path.normcase(str(self.directory.resolve())).encode()).hexdigest()[:20]
    @property
    def port(self):return 18000+int(self.instance_id[:8],16)%10000

def resolve_paths(root=CODE_ROOT,env=None):
    env=os.environ if env is None else env
    root=Path(root)
    explicit=env.get('KELE_PROFILE')
    # Recognize old installs without moving, rewriting or importing their files.
    if explicit is None and not env.get('KELE_HOME') and ((root/'config.json').is_file() or (root/'data/app.db').is_file()):
        return Paths(root,'legacy',False)
    profile=explicit if explicit is not None else 'default'
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,31}',profile):
        raise ValueError('档案标识只允许 1–32 位小写字母、数字、下划线或短横线')
    home=env.get('KELE_HOME')
    if home:
        base=Path(home).expanduser()
        if not base.is_absolute():raise ValueError('KELE_HOME 必须是绝对目录')
    elif os.name=='nt':
        base=Path(env.get('LOCALAPPDATA') or Path.home()/'AppData/Local')/'KeleCompanion'
    else:
        base=Path(env.get('XDG_DATA_HOME') or Path.home()/'.local/share')/'kele-companion'
    directory=base/'profiles'/profile
    for path in (base,base/'profiles',directory):
        if path.is_symlink():raise ValueError('个人档案目录不能使用符号链接')
    return Paths(directory,profile,True)

PATHS=resolve_paths()

def ensure_profile():
    if PATHS.managed:
        # Recheck before writing; selection itself never creates or migrates files.
        resolve_paths()
    PATHS.directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    PATHS.data.mkdir(exist_ok=True,mode=0o700)

def public_identity():
    return {'id':PATHS.profile_id,'mode':'personal' if PATHS.managed else 'legacy',
            'instance_id':PATHS.instance_id}
