"""Persistent self-play and a constellation sketchbook. Only new own-space files."""
from __future__ import annotations
import json
import sqlite3
import threading
import uuid
from . import own_space as space

LOCK=threading.RLock()
DIRECTIONS=[(x,y) for x in (-1,0,1) for y in (-1,0,1) if x or y]
STARS={
 'orion':('猎户座','腰带三颗星是辨认猎户座的一条常用线索。',[(.23,.2),(.72,.18),(.43,.49),(.51,.51),(.59,.53),(.27,.86),(.76,.83)],[(0,2),(1,4),(2,3),(3,4),(2,5),(4,6)]),
 'dipper':('北斗七星','北斗七星是大熊座的一部分，不是独立的星座。',[(.1,.28),(.27,.32),(.44,.49),(.58,.52),(.79,.36),(.87,.68),(.61,.77)],[(0,1),(1,2),(2,3),(3,4),(4,5),(5,6),(6,3)]),
 'cassiopeia':('仙后座','仙后座的五颗亮星常被连成一个W形。',[(.12,.28),(.29,.75),(.48,.38),(.67,.7),(.86,.18)],[(0,1),(1,2),(2,3),(3,4)]),
 'lyra':('天琴座','织女星属于天琴座，也是夏季大三角的一个顶点。',[(.22,.14),(.42,.43),(.67,.38),(.79,.79),(.52,.84)],[(0,1),(1,2),(2,3),(3,4),(4,1)]),
 'cygnus':('天鹅座','天鹅座的主要亮星形成近似十字形，常被叫作北十字。',[(.5,.12),(.48,.46),(.45,.88),(.13,.39),(.83,.55)],[(0,1),(1,2),(3,1),(1,4)]),
 'leo':('狮子座','狮子座的轩辕十四是一颗较亮的恒星。',[(.22,.24),(.36,.16),(.45,.3),(.34,.48),(.32,.75),(.82,.74),(.69,.44)],[(0,1),(1,2),(2,3),(3,4),(4,5),(5,6),(6,3)]),
}


def database():
    path=space.folder('activities').parent/'pastime-journeys.sqlite3'
    if path.is_symlink():raise ValueError('兴趣进度不能使用链接')
    conn=sqlite3.connect(path,timeout=10)
    conn.row_factory=sqlite3.Row
    conn.execute('CREATE TABLE IF NOT EXISTS snapshots(id INTEGER PRIMARY KEY AUTOINCREMENT,kind TEXT NOT NULL,data TEXT NOT NULL,created_at TEXT NOT NULL)')
    return conn


def latest(kind):
    conn=database()
    try:
        row=conn.execute('SELECT * FROM snapshots WHERE kind=? ORDER BY id DESC LIMIT 1',(kind,)).fetchone()
        return {**json.loads(row['data']),'version':row['id']} if row else None
    finally:conn.close()


def save(kind,data):
    conn=database()
    try:
        cur=conn.execute('INSERT INTO snapshots(kind,data,created_at) VALUES(?,?,?)',
                         (kind,json.dumps(data,ensure_ascii=False),space.now().isoformat()))
        conn.commit();return {**data,'version':cur.lastrowid}
    finally:conn.close()


def flips(board,position,player):
    if type(position) is not int or position<0 or position>=36 or board[position] or player not in (-1,1):return []
    y,x=divmod(position,6);out=[]
    for dx,dy in DIRECTIONS:
        a,b=x+dx,y+dy;line=[]
        while 0<=a<6 and 0<=b<6 and board[b*6+a]==-player:
            line.append(b*6+a);a+=dx;b+=dy
        if line and 0<=a<6 and 0<=b<6 and board[b*6+a]==player:out.extend(line)
    return out


def legal(board,player):return {i:flips(board,i,player) for i in range(36) if flips(board,i,player)}


def apply(board,position,player):
    captured=flips(board,position,player)
    if not captured:raise ValueError('这步不能落子')
    result=list(board)
    for i in captured+[position]:result[i]=player
    return result


def choose(board,player):
    options=legal(board,player)
    def value(position):
        next_board=apply(board,position,player)
        # Prefer corners, constrain the opponent's mobility, and avoid empty-corner traps.
        corner=position in (0,5,30,35)
        adjacent={7:0,10:5,25:30,28:35}
        trap=position in adjacent and board[adjacent[position]]==0
        return 100*corner-35*trap-4*len(legal(next_board,-player))+len(options[position])
    return max(options,key=value) if options else None


def reversi(config,store,llm):
    from . import agency
    agency.require('own_games')
    with LOCK:
        state=latest('reversi')
        if not state or state['state']=='finished':
            board=[0]*36
            board[14]=board[21]=1;board[15]=board[20]=-1
            state={'id':uuid.uuid4().hex,'board':board,'player':1,'moves':0,'state':'playing'}
        trace=[]
        for _ in range(12):
            player=state['player'];position=choose(state['board'],player)
            if position is None:
                if not legal(state['board'],-player):state['state']='finished';break
                trace.append({'player':player,'pass':True});state['player']=-player;continue
            state['board']=apply(state['board'],position,player);state['moves']+=1
            trace.append({'player':player,'row':position//6+1,'column':position%6+1})
            state['player']=-player
        if not legal(state['board'],1) and not legal(state['board'],-1):state['state']='finished'
        state={k:v for k,v in state.items() if k!='version'}
        state['black']=state['board'].count(1);state['white']=state['board'].count(-1)
        state=save('reversi',state)
    steps=sum(not step.get('pass') for step in trace)
    summary=f'实际自我对弈6×6黑白棋{steps}步，本局累计{state["moves"]}步，黑棋{state["black"]}枚、白棋{state["white"]}枚。'+('本局结束。' if state['state']=='finished' else '棋盘已存好，下次接着下。')
    board_svg=['<svg xmlns="http://www.w3.org/2000/svg" width="480" height="480" viewBox="0 0 480 480"><rect width="480" height="480" rx="24" fill="#638174"/>']
    for i,v in enumerate(state['board']):
        x,y=i%6*70+65,i//6*70+65
        board_svg.append(f'<rect x="{x-33}" y="{y-33}" width="66" height="66" rx="8" fill="#79988a"/>')
        if v:board_svg.append(f'<circle cx="{x}" cy="{y}" r="24" fill="{"#273b38" if v==1 else "#f5f0df"}"/>')
    board_svg.append('</svg>')
    preview=space.create('activities','黑白棋 · 棋盘快照',''.join(board_svg),'.svg')
    artifact=space.create('activities','黑白棋 · 第'+str(state['moves'])+'步','# 可乐的黑白棋\n\n'+summary+'\n\n```json\n'+json.dumps({'game':state,'trace':trace},ensure_ascii=False,indent=2)+'\n```')
    return {'title':'黑白棋 · 自己练一小局','summary':summary,'artifact':artifact,'preview':preview,'game':state,'steps_this_session':steps}


def stargazing(config,store,llm):
    from . import agency
    agency.require('own_atelier')
    with LOCK:
        old=latest('stargazing') or {'seen':[],'pages':0}
        unseen=[key for key in STARS if key not in old['seen']]
        key=(unseen or list(STARS))[old['pages']%len(unseen or STARS)]
        name,fact,points,lines=STARS[key]
        state=save('stargazing',{'seen':list(dict.fromkeys(old['seen']+[key])),'pages':old['pages']+1,'latest':key})
        parts=['<svg xmlns="http://www.w3.org/2000/svg" width="760" height="520" viewBox="0 0 760 520"><defs><radialGradient id="sky"><stop stop-color="#3d4b65"/><stop offset="1" stop-color="#1c293e"/></radialGradient></defs><rect width="760" height="520" rx="24" fill="url(#sky)"/>']
        # Coordinates are a stylized diagram, never an observation of the live sky.
        for a,b in lines:
            x,y=points[a];u,v=points[b]
            parts.append(f'<path d="M{110+x*540:.1f} {65+y*330:.1f}L{110+u*540:.1f} {65+v*330:.1f}" stroke="#b4c7df" stroke-width="1.5" opacity=".55"/>')
        for x,y in points:
            x,y=110+x*540,65+y*330
            parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="11" fill="#e9dbb1" opacity=".1"/><circle cx="{x:.1f}" cy="{y:.1f}" r="3.7" fill="#f3e9c8"/>')
        parts.append(f'<text x="38" y="449" fill="#f3e9c8" font-family="sans-serif" font-size="24">{name}</text><text x="38" y="481" fill="#a9b9ce" font-family="sans-serif" font-size="13">KELE SKY JOURNAL · {state["pages"]:02d} · 星形示意，非实时星空</text></svg>')
        preview=space.create('activities',name+' · 星座手账',''.join(parts),'.svg')
        summary=f'新建了第{state["pages"]}页星座手账：{name}。{fact}这是一张星形示意，不是通过摄像头观测，也不是此时此地的真实星空。'
        artifact=space.create('activities',name+' · 一页星座笔记','# '+name+'\n\n'+fact+'\n\n'+summary+'\n\n示意线条不表示星体真实距离；没有调用相机或定位。')
    return {'title':name+' · 星座手账','summary':summary,'artifact':artifact,'preview':preview,'theme':key,'progress':state}


def overview():return {'reversi':latest('reversi'),'sky':latest('stargazing'),'constellations':len(STARS)}
