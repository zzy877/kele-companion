"""Personal-instance isolation, legacy compatibility and private avatar validation."""
import base64,copy,hashlib,io,json,os,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from app import avatar_assets as assets,own_space,personalization,companion_hub
from app.runtime_paths import resolve_paths
from app.config import Config
from app.db import Store

ROOT=Path(__file__).resolve().parent
class ProfilePaths(unittest.TestCase):
    def test_two_profiles_have_distinct_paths_and_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            a=resolve_paths(root,{'KELE_HOME':str(root/'home'),'KELE_PROFILE':'alice'})
            b=resolve_paths(root,{'KELE_HOME':str(root/'home'),'KELE_PROFILE':'bob'})
            self.assertNotEqual(a.data,b.data);self.assertNotEqual(a.instance_id,b.instance_id)
            self.assertNotEqual(a.port,b.port);self.assertFalse(a.data.exists())
    def test_invalid_profile_names_never_escape(self):
        with tempfile.TemporaryDirectory() as temp:
            for name in ('../other','A','a/b','a\\b','.','x'*33,'',None):
                if name is None:continue
                with self.subTest(name=name),self.assertRaises(ValueError):
                    resolve_paths(Path(temp),{'KELE_HOME':temp,'KELE_PROFILE':name})
    def test_existing_install_is_not_migrated(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);config=root/'config.json';config.write_text('{"persona":{"name":"原来的伙伴"}}',encoding='utf-8')
            before=config.read_bytes();paths=resolve_paths(root,{})
            self.assertFalse(paths.managed);self.assertEqual(paths.config,config)
            fresh=resolve_paths(root,{'KELE_PROFILE':'new','KELE_HOME':str(root/'profiles-home')})
            self.assertTrue(fresh.managed);self.assertNotEqual(fresh.config,config)
            self.assertEqual(config.read_bytes(),before)
    def test_processes_write_separate_memory_and_configuration(self):
        with tempfile.TemporaryDirectory() as temp:
            env=dict(os.environ,KELE_HOME=temp)
            for key in tuple(env):
                if key.startswith(('DSH_AGF_','OPENAI_','DEEPSEEK_')):env.pop(key)
            script="""from app.config import CONFIG,DATA_DIR
from app.runtime_paths import ensure_profile,PATHS
from app.db import Store
ensure_profile();CONFIG.update({'persona':{'name':PATHS.profile_id}})
s=Store(DATA_DIR/'app.db',wal=False);s.add_message('user',PATHS.profile_id+' private memory');s.close_all()
"""
            for profile in ('alice','bob'):
                subprocess.run([sys.executable,'-X','utf8','-c',script],cwd=ROOT,env={**env,'KELE_PROFILE':profile},check=True,capture_output=True)
            import sqlite3
            for profile in ('alice','bob'):
                root=Path(temp)/'profiles'/profile
                self.assertEqual(json.loads((root/'config.json').read_text(encoding='utf-8'))['persona']['name'],profile)
                with sqlite3.connect(root/'data/app.db') as conn:
                    self.assertEqual(conn.execute('SELECT content FROM messages').fetchall(),[(profile+' private memory',)])
                conn.close()

class PersonalSettings(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)
        self.scope=patch.object(own_space,'ROOT',self.path/'own-space');self.scope.start()
        self.cfg=Config(self.path/'config.json');self.cfg.personal_instance=True
        self.store=Store(self.path/'data.db',wal=False)
    def tearDown(self):
        self.store.close_all();self.scope.stop();self.tmp.cleanup()
    def test_setup_is_private_and_does_not_clear_history(self):
        message=self.store.add_message('user','珍贵的旧原话')
        result=personalization.setup(self.cfg,self.store,{'name':'星星','call_name':'朋友','traits':['耐心','直接'],'relationship':'friend'})
        self.assertFalse(result['setup_required']);self.assertEqual(result['persona']['name'],'星星')
        self.assertEqual(result['relationship'],'friend')
        self.assertEqual(self.store.get_message(message['id'])['content'],'珍贵的旧原话')
        self.assertIn('不默认恋爱关系',personalization.prompt(self.cfg,self.store))
        self.assertNotIn('config.json',json.dumps(result))
    def test_custom_identity_and_stages_are_validated_and_legacy_stays_locked(self):
        companion_hub.anchor(self.cfg,self.store)
        companion_hub.protect_settings({'persona':{'name':'我的搭档'}},self.cfg,self.store)
        companion_hub.protect_stage('熟悉',self.cfg,self.store)
        for bad in ({'name':''},{'traits':'温柔'},{'name':'x'*33},{'shell':True},{'presence':'full'}):
            with self.assertRaises(ValueError):companion_hub.protect_settings({'persona':bad},self.cfg,self.store)
        self.cfg.personal_instance=False
        with self.assertRaises(ValueError):personalization.setup(self.cfg,self.store,{'name':'另一位'})
        with self.assertRaises(ValueError):companion_hub.protect_settings({'persona':{'name':'另一位'}},self.cfg,self.store)
    def test_connection_key_is_never_returned_and_invalid_http_rejected(self):
        connection={'base_url':'https://example.invalid/v1','api_key':'test-key-synthetic','model':'test-model'}
        result=personalization.setup(self.cfg,self.store,{'name':'伙伴','connection':connection})
        self.assertTrue(result['llm_configured']);self.assertNotIn(connection['api_key'],json.dumps(result))
        for url in ('http://example.invalid/v1','https://user:password@example.invalid/v1','https://example.invalid/v1?token=example'):
            with self.assertRaises(ValueError):personalization.setup(self.cfg,self.store,{'connection':{**connection,'base_url':url}})
    def test_avatar_picture_is_reencoded_and_original_unchanged(self):
        from PIL import Image,PngImagePlugin
        stream=io.BytesIO();info=PngImagePlugin.PngInfo();info.add_text('private-comment','synthetic metadata')
        Image.new('RGB',(40,60),(120,80,100)).save(stream,'PNG',pnginfo=info)
        original=stream.getvalue();source=self.path/'chosen.png';source.write_bytes(original)
        result=assets.upload({'kind':'portrait','data':base64.b64encode(original).decode(),'license_confirmed':True})
        self.assertEqual(result['mode'],'portrait')
        raw,mime=assets.read(result['portrait_url'].rsplit('/',1)[1]);self.assertEqual(mime,'image/png')
        with Image.open(io.BytesIO(raw)) as im:self.assertFalse(im.info)
        self.assertEqual(source.read_bytes(),original)
        before=self.store.count_messages();assets.update({'mode':'builtin'})
        self.assertEqual(self.store.count_messages(),before)
    def test_bad_asset_fields_and_paths_are_rejected(self):
        for payload in ({'kind':'portrait','data':'abc','license_confirmed':False},
                        {'kind':'file','data':'abc','license_confirmed':True},
                        {'kind':'portrait','data':'abc','license_confirmed':True,'path':'../other'}):
            with self.assertRaises(ValueError):assets.upload(payload)
        for name in ('../config.json','x.vrm','a'*64+'.png'):
            with self.assertRaises(ValueError):assets.read(name)
        for patch_value in ({'mode':'vrm'},{'colors':{'hair':'url(https://example.invalid)'}},{'profile':'other'},{'details':1}):
            with self.assertRaises(ValueError):assets.update(patch_value)
    def model(self,obj):
        block=json.dumps(obj,separators=(',',':')).encode();block+=b' '*((-len(block))%4)
        binary=b'\0'*4
        return struct.pack('<4sII',b'glTF',2,28+len(block)+len(binary))+struct.pack('<I4s',len(block),b'JSON')+block+struct.pack('<I4s',len(binary),b'BIN\0')+binary
    def valid_model(self):
        names=['hips','spine','head','leftUpperArm','leftLowerArm','leftHand','rightUpperArm','rightLowerArm','rightHand','leftUpperLeg','leftLowerLeg','leftFoot','rightUpperLeg','rightLowerLeg','rightFoot']
        return {'asset':{'version':'2.0'},'nodes':[{} for _ in names],'buffers':[{'byteLength':4}],
                'extensions':{'VRMC_vrm':{'specVersion':'1.0','humanoid':{'humanBones':{n:{'node':i} for i,n in enumerate(names)}}}}}
    def test_self_contained_model_and_external_resource_boundary(self):
        obj=self.valid_model();raw=self.model(obj);self.assertEqual(assets.model(raw),raw)
        for uri in ('https://example.invalid/private.png','file:///private.png','data:image/png;base64,AA=='):
            bad=copy.deepcopy(obj);bad['images']=[{'uri':uri}]
            with self.assertRaises(ValueError):assets.model(self.model(bad))
        bad=copy.deepcopy(obj);del bad['extensions']['VRMC_vrm']['humanoid']['humanBones']['head']
        with self.assertRaises(ValueError):assets.model(self.model(bad))
        shipped=(ROOT/'web/avatar3d/sample.vrm').read_bytes()
        self.assertEqual(assets.model(shipped),shipped)
    def test_assets_are_not_readable_from_a_second_profile(self):
        from PIL import Image
        stream=io.BytesIO();Image.new('RGB',(10,10)).save(stream,'PNG')
        result=assets.upload({'kind':'portrait','data':base64.b64encode(stream.getvalue()).decode(),'license_confirmed':True})
        name=result['portrait_url'].rsplit('/',1)[1]
        with patch.object(own_space,'ROOT',self.path/'another-profile'):
            with self.assertRaises(ValueError):assets.read(name)

    def test_malformed_model_fields_raise_validation_error(self):
        for patch_value in ({'extensions':[]},{'buffers':[None]},{'bufferViews':[None]},
                            {'extensions':{'VRMC_vrm':{'specVersion':'0.0'}}}):
            obj={**self.valid_model(),**patch_value}
            with self.subTest(patch=patch_value),self.assertRaises(ValueError):
                assets.model(self.model(obj))

class ProfileUtilities(unittest.TestCase):
    def test_voice_tools_write_only_selected_profile(self):
        with tempfile.TemporaryDirectory() as temp:
            env={**os.environ,'KELE_HOME':temp}
            for key in tuple(env):
                if key.startswith(('DSH_AGF_','OPENAI_','DEEPSEEK_')):env.pop(key)
            script='''import json
from unittest.mock import patch,Mock
import voice,change_voice,tune_voice
from app.runtime_paths import PATHS
assert voice.DATA_DIR==PATHS.data
assert change_voice.CONFIG_PATH==tune_voice.CONFIG_PATH==PATHS.config
with patch.object(voice,'VoiceEngine',return_value=Mock(speak=Mock(return_value={'ok':True}))):
    assert voice._set_voice(PATHS.profile_id)==0
data=tune_voice.load();assert data['voice']['tts_voice']==PATHS.profile_id
data['persona']['name']=PATHS.profile_id;tune_voice.save(data)
data=change_voice.load_config();data['voice']['tts_speed']=1.1;change_voice.save_config(data)
assert json.loads(PATHS.config.read_text(encoding='utf-8'))['persona']['name']==PATHS.profile_id
'''
            for profile in ('alice','bob'):
                subprocess.run([sys.executable,'-B','-X','utf8','-c',script],cwd=ROOT,
                               env={**env,'KELE_PROFILE':profile},check=True,capture_output=True)
            for profile in ('alice','bob'):
                value=json.loads((Path(temp)/'profiles'/profile/'config.json').read_text(encoding='utf-8'))
                self.assertEqual(value['voice']['tts_voice'],profile)
                self.assertEqual(value['persona']['name'],profile)

    def test_release_guard_rejects_personal_profiles_even_if_force_added(self):
        from tools.check_release import denied
        for name in ('profiles/alice/avatar.png','KeleCompanion/profiles/bob/note.md',
                     'nested/profiles/bob/config.json'):
            self.assertTrue(denied(name))

if __name__=='__main__':unittest.main()
