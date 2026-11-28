"""Private, content-addressed avatar assets. Never overwrite the shipped artwork."""
from __future__ import annotations
import base64,hashlib,io,json,math,os,re,struct,threading,uuid,warnings
from pathlib import Path
from . import own_space

LOCK=threading.RLock()
MAX_IMAGE=4*1024*1024
MAX_MODEL=16*1024*1024
COLORS={'top':'#e6d2cc','bottom':'#83968a','hair':'#594033','accent':'#bf9695'}
DEFAULT={'mode':'builtin','wardrobe':'rose','scene':'linen','framing':'portrait','details':True,'colors':COLORS}
FIELDS={'mode','wardrobe','scene','framing','details','colors'}
WARDROBES={'cocoa','mist','rose','sage','lavender','custom'}

def folder():
    root=own_space.ROOT
    path=root/'avatar'
    if root.is_symlink() or path.is_symlink():raise ValueError('形象目录不能使用链接')
    path.mkdir(parents=True,exist_ok=True)
    if path.resolve().parent!=root.resolve():raise ValueError('形象目录无效')
    return path

def _state():
    path=folder()/'appearance.json'
    if path.is_symlink():raise ValueError('外观设置不能使用链接')
    try:
        value=json.loads(path.read_text(encoding='utf-8'))
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):return {}

def _write(value):
    path=folder()/'appearance.json'
    if path.is_symlink():raise ValueError('外观设置不能使用链接')
    temporary=path.with_name(uuid.uuid4().hex+'.tmp')
    with temporary.open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False)
    os.replace(temporary,path)

def preferences():
    with LOCK:
        state=_state();value={**DEFAULT,**{k:v for k,v in state.items() if k in FIELDS}}
        value['colors']={**COLORS,**(state.get('colors') if isinstance(state.get('colors'),dict) else {})}
        for kind,ext in (('portrait','png'),('model','vrm')):
            filename=state.get(kind,'')
            value[kind+'_url']=('/api/personalization/assets/'+filename
                if re.fullmatch(r'[a-f0-9]{64}\.'+ext,filename) else '')
        return value

def update(patch):
    if not isinstance(patch,dict) or not patch or set(patch)-FIELDS:raise ValueError('外观设置字段无效')
    cleaned={}
    for key,value in patch.items():
        if key=='colors':
            if not isinstance(value,dict) or set(value)-set(COLORS):raise ValueError('配色字段无效')
            if any(not isinstance(v,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',v) for v in value.values()):raise ValueError('请选择有效的六位颜色')
            cleaned[key]={k:v.lower() for k,v in value.items()}
        elif key=='details':
            if type(value) is not bool:raise ValueError('装饰开关无效')
            cleaned[key]=value
        else:
            allowed={'mode':{'builtin','portrait','vrm'},'wardrobe':WARDROBES,
                     'scene':{'linen','garden','night'},'framing':{'full','portrait'}}[key]
            if not isinstance(value,str) or value not in allowed:raise ValueError('外观选项无效')
            cleaned[key]=value
    with LOCK:
        state=_state()
        if cleaned.get('mode')=='portrait' and not state.get('portrait'):raise ValueError('请先选择一张头像')
        if cleaned.get('mode')=='vrm' and not state.get('model'):raise ValueError('请先导入一个 VRM 1.0 模型')
        if 'colors' in cleaned:cleaned['colors']={**COLORS,**state.get('colors',{}),**cleaned['colors']}
        _write({**state,**cleaned})
        return preferences()

def _decode(value,limit):
    if not isinstance(value,str) or len(value)>((limit+2)//3)*4:raise ValueError('形象文件超过大小限制')
    try:raw=base64.b64decode(value,validate=True)
    except (ValueError,base64.binascii.Error):raise ValueError('形象上传数据无效') from None
    if not raw or len(raw)>limit:raise ValueError('形象文件为空或过大')
    return raw

def portrait(raw):
    from PIL import Image,ImageOps
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as im:
                if im.format not in ('PNG','JPEG','WEBP') or getattr(im,'n_frames',1)!=1:raise ValueError('只支持静态 PNG、JPEG 或 WebP')
                if im.width*im.height>16_000_000:raise ValueError('图片像素过大')
                image=ImageOps.exif_transpose(im).convert('RGBA')
                image.thumbnail((1200,1200))
                clean=Image.frombytes('RGBA',image.size,image.tobytes())
                stream=io.BytesIO();clean.save(stream,'PNG')
                return stream.getvalue()
    except (Image.DecompressionBombError,Image.DecompressionBombWarning,ValueError):
        raise ValueError('图片格式、像素或内容不符合要求') from None
    except Exception:raise ValueError('图片无法安全读取') from None

def model(raw):
    try:
        return _model(raw)
    except (TypeError,AttributeError,KeyError,IndexError,OverflowError,struct.error):
        raise ValueError('模型内部结构或资源字段无效') from None

def _model(raw):
    if len(raw)<28:raise ValueError('模型文件结构无效')
    magic,version,total=struct.unpack_from('<4sII',raw)
    if magic!=b'glTF' or version!=2 or total!=len(raw):raise ValueError('只支持自包含的 GLB 格式 VRM 1.0 文件')
    chunks=[];offset=12
    while offset<len(raw):
        if offset+8>len(raw):raise ValueError('模型分块无效')
        length,kind=struct.unpack_from('<I4s',raw,offset)
        if length%4 or offset+8+length>len(raw):raise ValueError('模型分块长度无效')
        chunks.append((kind,raw[offset+8:offset+8+length]));offset+=8+length
    if len(chunks)!=2 or chunks[0][0]!=b'JSON' or chunks[1][0]!=b'BIN\x00' or len(chunks[0][1])>2*1024*1024:
        raise ValueError('模型必须包含一段 JSON 和一段内置二进制资源')
    def invalid_constant(_):raise ValueError('模型包含无效数值')
    try:obj=json.loads(chunks[0][1],parse_constant=invalid_constant)
    except (ValueError,UnicodeError,RecursionError):raise ValueError('模型 JSON 无效') from None
    if not isinstance(obj,dict):raise ValueError('模型结构无效')
    def validate(value,depth=0):
        if depth>50:raise ValueError('模型嵌套过深')
        if isinstance(value,dict):
            if 'uri' in value:raise ValueError('模型含外部或内嵌 URI，请先导出为完全内置的 VRM')
            for child in value.values():validate(child,depth+1)
        elif isinstance(value,list):
            for child in value:validate(child,depth+1)
        elif isinstance(value,float) and not math.isfinite(value):raise ValueError('模型数值无效')
    validate(obj)
    vrm=obj.get('extensions',{}).get('VRMC_vrm')
    if not isinstance(vrm,dict) or vrm.get('specVersion')!='1.0':raise ValueError('当前支持 VRM 1.0；其他模型请先转换')
    nodes=obj.get('nodes',[])
    if not isinstance(nodes,list) or not nodes or len(nodes)>1000:raise ValueError('模型节点过多或无效')
    bones=vrm.get('humanoid',{}).get('humanBones',{})
    required={'hips','spine','head','leftUpperArm','leftLowerArm','leftHand','rightUpperArm','rightLowerArm','rightHand',
              'leftUpperLeg','leftLowerLeg','leftFoot','rightUpperLeg','rightLowerLeg','rightFoot'}
    if not isinstance(bones,dict) or not required.issubset(bones):raise ValueError('模型缺少必要的人形骨骼')
    for bone in bones.values():
        index=bone.get('node') if isinstance(bone,dict) else None
        if type(index) is not int or not 0<=index<len(nodes):raise ValueError('模型骨骼索引无效')
    if len(obj.get('meshes',[]))>256 or len(obj.get('textures',[]))>64:raise ValueError('模型资源过多')
    supported={'VRMC_vrm','VRMC_materials_mtoon','VRMC_springBone','VRMC_node_constraint','KHR_materials_unlit',
               'KHR_texture_transform','KHR_materials_emissive_strength','KHR_materials_pbrSpecularGlossiness'}
    if set(obj.get('extensionsUsed',[]))-supported:raise ValueError('模型包含当前不支持的渲染扩展')
    buffers=obj.get('buffers',[])
    if len(buffers)!=1 or type(buffers[0].get('byteLength')) is not int or not 0<buffers[0]['byteLength']<=len(chunks[1][1]):raise ValueError('模型二进制资源无效')
    for view in obj.get('bufferViews',[]):
        start=view.get('byteOffset',0);length=view.get('byteLength',0)
        if view.get('buffer')!=0 or type(start) is not int or type(length) is not int or min(start,length)<0 or start+length>buffers[0]['byteLength']:raise ValueError('模型资源范围无效')
    return raw

def upload(payload):
    if not isinstance(payload,dict) or set(payload)!={'kind','data','license_confirmed'} or payload['license_confirmed'] is not True:raise ValueError('请确认你有权在本机使用该形象')
    kind=payload['kind']
    if kind not in ('portrait','model'):raise ValueError('形象类型无效')
    raw=_decode(payload['data'],MAX_IMAGE if kind=='portrait' else MAX_MODEL)
    raw=portrait(raw) if kind=='portrait' else model(raw)
    filename=hashlib.sha256(raw).hexdigest()+('.png' if kind=='portrait' else '.vrm')
    with LOCK:
        target=folder()/filename
        if target.is_symlink():raise ValueError('形象文件不能使用链接')
        if not target.exists():
            with target.open('xb') as stream:stream.write(raw)
        state=_state();state[kind]=filename;state['mode']='portrait' if kind=='portrait' else 'vrm'
        _write(state)
        return preferences()

def read(filename):
    if not isinstance(filename,str) or not re.fullmatch(r'[a-f0-9]{64}\.(png|vrm)',filename):raise ValueError('形象资源不存在')
    with LOCK:
        state=_state()
        if filename not in (state.get('portrait'),state.get('model')):raise ValueError('形象资源不属于当前形象')
        path=folder()/filename
        if path.is_symlink() or not path.is_file():raise ValueError('形象资源不存在')
        return path.read_bytes(),'image/png' if filename.endswith('.png') else 'model/gltf-binary'
