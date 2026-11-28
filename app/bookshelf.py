"""只读可乐自己的公开作品，搜索与分页不修改已有文件。"""
from __future__ import annotations
import json
import re
from . import own_space as space, inner_life

KINDS={'all':'全部作品','diary':'日记','activities':'故事与画作','music':'原创声音','video':'视频报告'}
NAME=r'\d{8}-\d{6}-[0-9a-f]{12}\.(?:md|wav|svg)'

def labels():
    # 原执行索引提供作品标题，读取完整证据集，避免旧作品超过展示上限后失去标题。
    conn=inner_life.database()
    try:
        rows=conn.execute('SELECT data FROM evidence').fetchall()+conn.execute('SELECT data FROM notebooks').fetchall()
    finally:conn.close()
    result={}
    for row in rows:
        try:
            data=json.loads(row['data']);artifact=data.get('artifact') or {}
            if artifact.get('kind') in KINDS and isinstance(artifact.get('filename'),str):
                result[(artifact['kind'],artifact['filename'])]=str(artifact.get('title') or data.get('title') or '')[:160]
        except (ValueError,AttributeError,TypeError):continue
    return result

def list_works(query='',kind='all',before=None,limit=8):
    if not isinstance(query,str) or len(query)>80:raise ValueError('搜索词请控制在80字以内')
    if not isinstance(kind,str) or kind not in KINDS:raise ValueError('请选择已有作品类别')
    if type(limit) is not int or not 1<=limit<=20:raise ValueError('每页只能查看1到20份作品')
    if before is not None and (not isinstance(before,str) or not re.fullmatch(NAME+r'\|(?:diary|activities|music|video)',before)):raise ValueError('书架翻页编号不正确')
    titles=labels();found=[];query=query.strip().casefold()
    for category in KINDS:
        if category=='all' or kind not in ('all',category):continue
        for path in space.folder(category).iterdir():
            if not re.fullmatch(NAME,path.name) or path.is_symlink() or not path.is_file():continue
            content=''
            try:
                if path.suffix=='.md':
                    # 有界只读，不加载长视频或未知大文件的全部内容。
                    with path.open('r',encoding='utf-8') as f:content=f.read(200000)
                heading=re.search(r'^#\s+([^\n]+)',content)
                title=titles.get((category,path.name)) or (heading[1].strip()[:160] if heading else ('原创声音' if path.suffix=='.wav' else '自己的画作')+' · '+path.name[:8])
                if query and query not in (title+'\n'+content).casefold():continue
                key=path.name+'|'+category
                found.append({'key':key,'title':title,'kind':category,'label':KINDS[category],
                              'format':path.suffix[1:],'preview':re.sub(r'\s+',' ',content[:700])[:170],
                              'artifact':{'kind':category,'filename':path.name,'title':title}})
            except (OSError,UnicodeError):continue
    found.sort(key=lambda x:x['key'],reverse=True);total=len(found)
    items=[item for item in found if before is None or item['key']<before]
    return {'items':items[:limit],'total':total,'next_before':items[limit-1]['key'] if len(items)>limit else None,'kinds':KINDS,
            'search_scope':'标题与每份文字作品前20万字；不搜索照片、内部事件或你的个人文件'}

def read(kind,name):
    if not isinstance(kind,str) or kind not in KINDS or kind=='all' or not isinstance(name,str) or not re.fullmatch(NAME,name):raise ValueError('只能翻开可乐自己的文字、画作和声音作品')
    path=space.folder(kind)/name
    if path.is_symlink() or not path.is_file():raise ValueError('这份作品暂时找不到，已有记录不会删除')
    text=''
    if path.suffix=='.md':
        with path.open('r',encoding='utf-8',newline='') as f:text=f.read(200001)
    return {'artifact':{'kind':kind,'filename':name},'format':path.suffix[1:],'text':text[:200000],
            'truncated':len(text)>200000,'note':'这里显示保存的作品原文；想象和故事不等于真实经历，声音未自动播放。'}

def chat_reply(text):
    commands={'看看你最近的作品':'all','你最近写了什么日记':'diary','看看你最近的日记':'diary','看看你最近的旋律':'music'}
    kind=commands.get(str(text or '').strip())
    if not kind:return None
    data=list_works(kind=kind,limit=3)
    if not data['items']:return '这类作品还没有保存，可以在我的小工作室里新建一份。'
    return '书架上最近保存了：'+ '；'.join('「'+i['title']+'」' for i in data['items'])+'。在“作品书架”可以翻开原文件；故事是创作，声音也不会自动播放。'
