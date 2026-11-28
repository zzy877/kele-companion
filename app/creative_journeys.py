"""Offline hobbies with reproducible results and append-only snapshots."""
import json
import random
import uuid
from collections import deque
from . import cozy_pastimes as journal, own_space as space


def make_maze(seed, size=9):
    rng=random.Random(seed);edges=[];seen={0};stack=[0]
    while stack:
        here=stack[-1];x,y=here%size,here//size
        options=[b*size+a for a,b in ((x-1,y),(x+1,y),(x,y-1),(x,y+1))
                 if 0<=a<size and 0<=b<size and b*size+a not in seen]
        if not options:stack.pop();continue
        there=rng.choice(options);edges.append([here,there]);seen.add(there);stack.append(there)
    graph={i:[] for i in range(size*size)}
    for a,b in edges:graph[a].append(b);graph[b].append(a)
    queue=deque([0]);parents={0:None}
    while queue:
        here=queue.popleft()
        for there in graph[here]:
            if there not in parents:parents[there]=here;queue.append(there)
    route=[size*size-1]
    while parents[route[-1]] is not None:route.append(parents[route[-1]])
    return edges,list(reversed(route))


def maze(config,store,llm):
    from . import agency
    agency.require('own_games')
    with journal.LOCK:
        state=journal.latest('maze')
        if not state or state['state']=='finished':
            seed=uuid.uuid4().hex;edges,route=make_maze(seed)
            state={'id':seed,'size':9,'edges':edges,'route':route,'cursor':0,'state':'playing'}
        before=state['cursor'];state['cursor']=min(len(state['route'])-1,before+12)
        if state['cursor']==len(state['route'])-1:state['state']='finished'
        state=journal.save('maze',{k:v for k,v in state.items() if k!='version'})
        size=state['size'];unit=44;offset=40;opened={tuple(sorted(e)) for e in state['edges']}
        parts=['<svg xmlns="http://www.w3.org/2000/svg" width="476" height="508" viewBox="0 0 476 508"><rect width="476" height="508" rx="24" fill="#f5efe3"/><g stroke="#758d80" stroke-width="2.5" stroke-linecap="round">']
        def line(x,y,u,v):parts.append(f'<path d="M{x} {y}L{u} {v}"/>')
        for y in range(size):
            for x in range(size):
                i=y*size+x;px,py=offset+x*unit,offset+y*unit
                if y==0:line(px,py,px+unit,py)
                if x==0:line(px,py,px,py+unit)
                if x==size-1 or tuple(sorted((i,i+1))) not in opened:line(px+unit,py,px+unit,py+unit)
                if y==size-1 or tuple(sorted((i,i+size))) not in opened:line(px,py+unit,px+unit,py+unit)
        parts.append('</g>')
        points=' '.join(f'{offset+(i%size+.5)*unit},{offset+(i//size+.5)*unit}' for i in state['route'][:state['cursor']+1])
        parts.append(f'<polyline points="{points}" fill="none" stroke="#cf9c93" stroke-width="6" stroke-linejoin="round" stroke-linecap="round"/>')
        for i,color in [(0,'#829f8b'),(80,'#b98c76'),(state['route'][state['cursor']],'#665e76')]:
            parts.append(f'<circle cx="{offset+(i%size+.5)*unit}" cy="{offset+(i//size+.5)*unit}" r="7" fill="{color}"/>')
        parts.append('<text x="40" y="477" font-family="sans-serif" font-size="16" fill="#676d63">KELE · MAZE WALK · 保存每一步</text></svg>')
        summary=f'在自己的9×9迷宫中前进{state["cursor"]-before}步，累计{state["cursor"]}/{len(state["route"])-1}步。'+('已到达出口。' if state['state']=='finished' else '路线已保存，下次继续。')
        preview=space.create('activities','迷宫散步 · 路线快照',''.join(parts),'.svg')
        artifact=space.create('activities','迷宫散步 · 寻路笔记','# 迷宫散步\n\n'+summary+'\n\n这是程序生成并求解的迷宫，不是现实出行。\n\n```json\n'+json.dumps(state,ensure_ascii=False,indent=2)+'\n```')
        return {'title':'迷宫散步 · 找到一条小路','summary':summary,'preview':preview,'artifact':artifact,'game':state}


def mosaic(config,store,llm):
    from . import agency
    agency.require('own_atelier')
    with journal.LOCK:
        old=journal.latest('mosaic') or {'pages':0};page=old['pages']+1
        themes=[('日落小山',['#f6e8ce','#e5b48c','#a9b6a0','#677f77']),('暮色月湾',['#343c58','#e9d6ae','#7c8b9f','#505e7b']),('清晨花田',['#eef2dc','#f1ce8a','#b5c5a1','#7e9c7f']),('汽水海岸',['#e5ede9','#f6d4a2','#9cbfbd','#668f98'])]
        title,palette=themes[(page-1)%len(themes)];rng=random.Random(page*181);cells=[]
        for y in range(16):
            for x in range(20):
                hill=9+int(2*__import__('math').sin(x*.37+page))
                value=3 if y>hill+2 else 2 if y>hill else 1 if (x-14)**2+(y-4)**2<7 else 0
                if y>hill and rng.random()<.13:value=1
                cells.append(value)
        parts=['<svg xmlns="http://www.w3.org/2000/svg" width="664" height="576" viewBox="0 0 664 576"><rect width="664" height="576" rx="26" fill="#fcf8ef"/>']
        for i,v in enumerate(cells):parts.append(f'<rect x="{32+i%20*30}" y="{28+i//20*30}" width="28" height="28" rx="4" fill="{palette[v]}"/>')
        parts.append(f'<text x="32" y="545" font-family="sans-serif" font-size="18" fill="#726b65">{title} · KELE PIXEL {page:02d}</text></svg>')
        preview=space.create('activities',title+' · 像素拼贴',''.join(parts),'.svg')
        state=journal.save('mosaic',{'pages':page,'theme':title,'palette':palette,'cells':cells})
        summary=f'用4种颜色拼好了第{page}张像素画“{title}”，共320块色片，原始配色和格子也保存了。'
        artifact=space.create('activities',title+' · 拼贴笔记','# '+title+'\n\n'+summary+'\n\n```json\n'+json.dumps(state,ensure_ascii=False,indent=2)+'\n```')
        return {'title':title+' · 像素拼贴','summary':summary,'preview':preview,'artifact':artifact,'progress':state}
