"""Personal-instance identity and appearance. No cross-profile APIs or history rewrites."""
from __future__ import annotations
import json,re,threading
from urllib.parse import urlsplit
from .runtime_paths import public_identity

LOCK=threading.RLock()
TRAITS=['温柔','有点调皮','说话直接不绕弯']
RELATIONSHIPS={
 'companion':'亲近自然的日常陪伴，彼此尊重，有自己的看法，不查岗、不施压',
 'friend':'像熟悉的朋友，轻松真诚，认真倾听与一起探讨，不默认恋爱或亲昵称呼',
 'study':'像耐心的学习搭档，讨论问题讲清依据，允许分歧，鼓励独立思考',
}

def editable(config):return getattr(config,'personal_instance',False) is True

def _text(value,label,limit,empty=False):
    if not isinstance(value,str) or len(value)>limit or any(ord(c)<32 and c not in '\n\t' for c in value):
        raise ValueError(label+'格式无效或超过长度限制')
    value=value.strip()
    if not empty and not value:raise ValueError(label+'不能为空')
    return value

def validate_persona(patch):
    allowed={'name','user_call_name','traits','catchphrases','extra_prompt','relationship_style','presence','self_disclosure'}
    if not isinstance(patch,dict) or not patch or set(patch)-allowed:raise ValueError('人格设置字段无效')
    result={}
    for key,value in patch.items():
        if key in ('traits','catchphrases'):
            if not isinstance(value,list) or not 1<=len(value)<=8:raise ValueError('性格与口语习惯须为 1–8 项')
            result[key]=[_text(item,'条目',40) for item in value]
        elif key=='presence':
            if value not in ('none','virtual'):raise ValueError('请选择真实边界明确的角色生活方式')
            result[key]=value
        elif key=='self_disclosure':
            if value not in ('honest','persona'):raise ValueError('身份表达方式无效')
            result[key]=value
        else:
            result[key]=_text(value,key,{'name':32,'user_call_name':32,'extra_prompt':1600,'relationship_style':300}[key],empty=key in ('user_call_name','extra_prompt'))
    return result

def overview(config,store):
    from . import avatar_assets
    return {'profile':public_identity(),'editable':editable(config),
            'setup_required':editable(config) and not bool(store.get_state('personal_setup_complete')),
            'persona':config.section('persona'),'relationship':store.get_state('personal_relationship','companion'),
            'appearance':avatar_assets.preferences(),
            'relationship_options':{k:v for k,v in RELATIONSHIPS.items()},
            'llm_configured':bool(config.get('llm','api_key',''))}

def setup(config,store,payload):
    if not editable(config):raise ValueError('已有个人版本的身份保持保护；请使用独立档案创建新的伙伴')
    if not isinstance(payload,dict) or set(payload)-{'name','call_name','traits','relationship','connection'}:
        raise ValueError('创建伙伴的字段无效')
    relationship=payload.get('relationship','companion')
    if not isinstance(relationship,str) or relationship not in RELATIONSHIPS:raise ValueError('陪伴方式无效')
    patch=validate_persona({'name':payload.get('name','可乐'),'user_call_name':payload.get('call_name',''),
                           'traits':payload.get('traits',TRAITS),'relationship_style':RELATIONSHIPS[relationship]})
    settings={'persona':patch}
    connection=payload.get('connection')
    if connection is not None:
        if not isinstance(connection,dict) or set(connection)!={'base_url','api_key','model'}:raise ValueError('模型连接字段无效')
        base=_text(connection['base_url'],'模型服务地址',240);url=urlsplit(base)
        if url.username or url.password or url.query or url.fragment or not url.hostname:raise ValueError('模型地址不能携带凭据或查询参数')
        if url.scheme!='https' and not (url.scheme=='http' and url.hostname in ('127.0.0.1','localhost','::1')):raise ValueError('外部模型服务必须使用 HTTPS')
        key=_text(connection['api_key'],'模型密钥',512,empty=url.hostname in ('127.0.0.1','localhost','::1'))
        settings['llm']={'base_url':base,'api_key':key,'model':_text(connection['model'],'模型名称',120)}
    with LOCK:
        config.update(settings)
        store.set_state('personal_relationship',relationship)
        # Never replace a real relationship stage or clear emotion/memory when editing.
        if not store.get_state('personal_setup_complete'):
            store.set_state('stage_override',None)
        store.set_state('personal_setup_complete',True)
        refresh_anchor(config,store)
    return overview(config,store)

def prompt(config,store):
    if not editable(config):return ''
    selected=store.get_state('personal_relationship','companion')
    return ('\n【本个人档案的相处方式】'+RELATIONSHIPS.get(selected,RELATIONSHIPS['companion'])+
            '。这份档案只属于当前使用者，不沿用开发者或其他人的称呼和经历。'
            '名字和个性以当前档案为准；若选择朋友或学习搭档，不默认恋爱关系，即使互动阶段变得亲近也不称对方老公老婆。')

def refresh_anchor(config,store):
    if not editable(config):return
    from . import companion_hub
    old=companion_hub.get('identity_anchor')
    core={'persona':config.section('persona'),'stage_override':store.get_state('stage_override')}
    import hashlib
    from . import own_space
    record={**core,'digest':hashlib.sha256(json.dumps(core,ensure_ascii=False,sort_keys=True).encode()).hexdigest(),
            'stage_at_upgrade':store.get_state('stage_override'),'created_at':own_space.now().isoformat()}
    if old and old.get('digest')==record['digest']:return
    if old:
        conn=companion_hub.database()
        try:
            conn.execute('INSERT INTO events(kind,data,created_at) VALUES(?,?,?)',
                         ('identity_revision',json.dumps(old,ensure_ascii=False),own_space.now().isoformat()))
            conn.commit()
        finally:conn.close()
    companion_hub.set_value('identity_anchor',record)
