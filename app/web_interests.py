"""Varied, user-editable browsing preferences; history records actual choices."""
from __future__ import annotations
import json,random
from . import own_space,web_safety

TOPICS=['自然风景','天文宇宙','科学小实验','轻音乐','美术与设计','历史文化','旅行与美食','动画与轻喜剧']
EXAMPLES={'自然风景':'自然纪录片 官方 免费','天文宇宙':'宇宙 天文 科普 官方',
 '科学小实验':'科学小实验 科普 官方','轻音乐':'原创 轻音乐 纯音乐',
 '美术与设计':'美术 艺术 博物馆','历史文化':'历史 文物 纪录片 官方 免费',
 '旅行与美食':'旅行 风景 美食 官方','动画与轻喜剧':'动画 搞笑 官方 免费'}
DEFAULT_SITES=['哔哩哔哩','百度百科','央视网','故宫博物院','中国数字科技馆','中国国家地理','中国科普博览','中国美术馆']

def path():
    own_space.ROOT.mkdir(parents=True,exist_ok=True)
    target=own_space.ROOT/'web-interests.json'
    if own_space.ROOT.is_symlink() or target.is_symlink():raise ValueError('兴趣设置不能使用链接')
    return target

def settings():
    try:data=json.loads(path().read_text(encoding='utf-8'))
    except (OSError,ValueError):data={}
    if not isinstance(data,dict):data={}
    for key in ('topics','sites','excluded'):
        if key in data and (not isinstance(data[key],list) or any(not isinstance(x,str) or not x.strip() or len(x)>80 for x in data[key])):data.pop(key)
    if not data.get('topics'):data['topics']=TOPICS
    if not data.get('sites') or any(s not in web_safety.SITES for s in data['sites']):data['sites']=DEFAULT_SITES
    return {'topics':data.get('topics',TOPICS),'sites':data.get('sites',DEFAULT_SITES),'excluded':data.get('excluded',[])}

def save(data):
    if set(data)!={'topics','sites','excluded'}:raise ValueError('兴趣设置需要话题、站点和不想看的内容')
    for key,cap in [('topics',24),('sites',len(web_safety.SITES)),('excluded',30)]:
        values=data[key]
        if not isinstance(values,list) or len(values)>cap or any(not isinstance(x,str) or not x.strip() or len(x)>80 for x in values):raise ValueError('兴趣列表格式不正确')
        data[key]=list(dict.fromkeys(x.strip() for x in values))
    if not data['topics'] or not data['sites'] or any(s not in web_safety.SITES for s in data['sites']):raise ValueError('至少保留一个兴趣和一个已接入的公开站点')
    for query in data['topics']:web_safety.safe_query(query)
    path().write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    return settings()

def choose(store,config):
    prefs=settings();history=store.get_state('kele_web_choices',[]) or []
    recent=history[-8:];topics=prefs['topics'];sites=prefs['sites']
    excluded=prefs['excluded']
    candidates=[t for t in topics if not any(x.casefold() in t.casefold() for x in excluded)]
    if not candidates:raise ValueError('当前兴趣均被排除，请调整不想看的内容')
    topic=random.choices(candidates,weights=[1/(1+sum(h.get('topic')==t for h in recent)*4) for t in candidates])[0]
    choices=[s for s in sites if not recent or s!=recent[-1].get('site')] or sites
    site=random.choice(choices)
    # Avoid repeating a topic on consecutive sessions whenever alternatives exist.
    if recent and topic==recent[-1].get('topic') and len(candidates)>1:topic=random.choice([t for t in candidates if t!=topic])
    selected={'site':site,'topic':topic,'query':EXAMPLES.get(topic,topic),'created_at':own_space.now().isoformat()}
    store.set_state('kele_web_choices',(history+[selected])[-60:])
    return selected

def permitted_title(title):
    return not any(x.casefold() in str(title).casefold() for x in settings()['excluded'])
