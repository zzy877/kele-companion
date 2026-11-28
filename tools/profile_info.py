"""Print non-secret profile metadata for the Windows shortcut installer."""
from pathlib import Path
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from app.config import CONFIG
from app.runtime_paths import PATHS

if __name__=='__main__':
    print(json.dumps({'name':CONFIG.get('persona','name','Kele'),'data':str(PATHS.data),
                     'home':str(PATHS.directory.parent.parent),'profile':PATHS.profile_id,
                     'managed':PATHS.managed,'instance':PATHS.instance_id}))
