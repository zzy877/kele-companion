"""可持续的独处娱乐：2048、主题画作、合成环境音和自己的工作室。

执行器只接收枚举和本模块创建的作品ID，不接受系统命令或任意路径。
"""
from __future__ import annotations
import array
import io
import json
import math
import os
import random
import sqlite3
import threading
import uuid
import wave
from . import own_space as space

LOCK=threading.RLock()
KINDS={'arcade':'玩一会2048','atelier':'画一张主题画','soundscape':'做一段环境音','reversi':'练一局黑白棋','stargazing':'画一页星座手账','maze':'迷宫散步','mosaic':'像素拼贴','sudoku':'数字小花园','pairs':'翻牌花园'}
THEMES={'moon':'月色山谷','forest':'森林微光','sea':'海边日落','rain':'雨夜小窗'}
SOUNDS={'rain':'柔和雨声','sea':'海浪起伏','chimes':'风铃与长音'}

def database():
    path=space.folder('activities').parent/'leisure.sqlite3'
    if path.is_symlink():raise ValueError('娱乐数据库不能使用链接')
    conn=sqlite3.connect(path,timeout=10);conn.row_factory=sqlite3.Row
    conn.executescript('''
CREATE TABLE IF NOT EXISTS game_versions(id INTEGER PRIMARY KEY AUTOINCREMENT,game_id TEXT NOT NULL,data TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS creations(id INTEGER PRIMARY KEY AUTOINCREMENT,kind TEXT NOT NULL,data TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS decisions(id INTEGER PRIMARY KEY AUTOINCREMENT,kind TEXT NOT NULL,reason TEXT NOT NULL,data TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS desktop_visits(id INTEGER PRIMARY KEY AUTOINCREMENT,data TEXT NOT NULL,created_at TEXT NOT NULL);
''')
    return conn

def append(table,fields,values):
    conn=database()
    try:
        cur=conn.execute(f'INSERT INTO {table}({fields},created_at) VALUES({",".join("?" for _ in values)},?)',(*values,space.now().isoformat()))
        conn.commit();return cur.lastrowid
    finally:conn.close()

def rows(table,limit=12):
    conn=database()
    try:
        return [{**dict(r),'data':json.loads(r['data'])} for r in conn.execute(f'SELECT * FROM {table} ORDER BY id DESC LIMIT ?',(min(100,max(1,int(limit))),))]
    finally:conn.close()

def move(board,direction):
    """标准2048：每个方块单步最多合并一次，返回增量分数。"""
    if direction not in ('left','right','up','down'):raise ValueError('不支持的棋盘方向')
    output=list(board);score=0
    for line in range(4):
        indices=[line*4+i for i in range(4)] if direction in ('left','right') else [i*4+line for i in range(4)]
        if direction in ('right','down'):indices.reverse()
        values=[board[i] for i in indices if board[i]];packed=[];cursor=0
        while cursor<len(values):
            if cursor+1<len(values) and values[cursor]==values[cursor+1]:
                packed.append(values[cursor]*2);score+=values[cursor]*2;cursor+=2
            else:packed.append(values[cursor]);cursor+=1
        packed.extend([0]*(4-len(packed)))
        for index,value in zip(indices,packed):output[index]=value
    return output,score

def spawn(board,rng):
    result=list(board);empty=[i for i,v in enumerate(result) if not v]
    if empty:result[rng.choice(empty)]=4 if rng.random()<.1 else 2
    return result

def moves(board):return {d:move(board,d) for d in ('left','right','up','down') if move(board,d)[0]!=board}

def game():
    latest=rows('game_versions',1)
    return {**latest[0]['data'],'version':latest[0]['id']} if latest else None

def save_game(item):
    data={k:v for k,v in item.items() if k!='version'}
    return {**data,'version':append('game_versions','game_id,data',(data['id'],json.dumps(data,ensure_ascii=False)))}

def arcade(config,store,llm):
    from . import agency
    agency.require('own_arcade')
    rng=random.Random(uuid.uuid4().hex)
    with LOCK:
        current=game()
        if not current or current['state']=='finished':
            current={'id':uuid.uuid4().hex,'board':spawn(spawn([0]*16,rng),rng),'score':0,'moves':0,'state':'playing'}
        trace=[]
        for _ in range(36):
            options=moves(current['board'])
            if not options:current['state']='finished';break
            # 确定可核对的局部策略：空格优先，其次合并得分和最大数字留在角落。
            direction,(next_board,gain)=max(options.items(),key=lambda item:(item[1][0].count(0)*24+item[1][1]+max(item[1][0])*int(max(item[1][0]) in [item[1][0][i] for i in (0,3,12,15)])))
            next_board=spawn(next_board,rng)
            current={**current,'board':next_board,'score':current['score']+gain,'moves':current['moves']+1}
            trace.append({'direction':direction,'gain':gain,'board':next_board})
        if not moves(current['board']):current['state']='finished'
        current=save_game(current)
    summary=f'实际玩了2048的{len(trace)}步，这局累计{current["moves"]}步、{current["score"]}分，最大方块{max(current["board"])}。'+('本局结束。' if current['state']=='finished' else '棋盘已保存，下次从这里继续。')
    artifact=space.create('activities','2048 · 第'+str(current['moves'])+'步','# 可乐的2048棋谱\n\n'+summary+'\n\n```json\n'+json.dumps({'game':current,'moves_this_session':trace},ensure_ascii=False,indent=2)+'\n```\n')
    return {'title':'2048 · 玩了一小会','summary':summary,'artifact':artifact,'game':current,'coverage':f'本次实际执行{len(trace)}步'}

def atelier(config,store,llm):
    from . import agency
    agency.require('own_atelier')
    history=rows('creations',30);art=[r for r in history if r['kind']=='atelier'];previous=art[0]['data'].get('theme') if art else None
    conn=database()
    try:edition=conn.execute("SELECT COUNT(*) FROM creations WHERE kind='atelier'").fetchone()[0]+1
    finally:conn.close()
    rng=random.Random(uuid.uuid4().hex);theme=rng.choice([k for k in THEMES if k!=previous])
    palettes={'moon':('#17243b','#eccd9c','#73829c'),'forest':('#19372e','#c5dca5','#4d8270'),'sea':('#233e61','#ffc68c','#689da9'),'rain':('#262c46','#b6cde4','#737c9a')}
    bg,light,ink=palettes[theme];parts=[f'<svg xmlns="http://www.w3.org/2000/svg" width="760" height="480" viewBox="0 0 760 480"><rect width="760" height="480" rx="20" fill="{bg}"/>']
    for _ in range(65):
        x,y,r=rng.randint(15,745),rng.randint(15,315),rng.uniform(1,3)
        parts.append(f'<circle cx="{x}" cy="{y}" r="{r:.1f}" fill="{light}" opacity="{rng.uniform(.3,.9):.2f}"/>')
    parts.append(f'<circle cx="{rng.randint(450,620)}" cy="{rng.randint(80,150)}" r="{rng.randint(35,60)}" fill="{light}"/>')
    for layer in range(3):
        y=300+layer*44
        parts.append(f'<path d="M0 {y} Q180 {y-90} 380 {y} T760 {y} V480 H0Z" fill="{ink}" opacity="{.35+layer*.25}"/>')
    if theme=='forest':
        for x in range(40,730,65):parts.append(f'<path d="M{x} 420 l25 -130 25 130Z" fill="{bg}"/>')
    if theme=='rain':
        for x in range(20,750,24):parts.append(f'<path d="M{x} 30 l-30 200" stroke="{light}" opacity=".23"/>')
    parts.append(f'<text x="28" y="451" fill="{light}" font-family="sans-serif" font-size="15">KELE ATELIER · {edition:02d}</text></svg>')
    title=THEMES[theme]+' · 主题画';artifact=space.create('activities',title,''.join(parts),'.svg')
    return {'title':title,'summary':'新建了一张“'+THEMES[theme]+'”主题矢量画，65个光点和三层山丘。已保存源作品；未声称用视觉模型欣赏过画面。','artifact':artifact,'theme':theme}

def soundscape(config,store,llm):
    from . import agency
    agency.require('own_soundscapes')
    history=[r for r in rows('creations',30) if r['kind']=='soundscape'];previous=history[0]['data'].get('theme') if history else None
    rng=random.Random(uuid.uuid4().hex);theme=rng.choice([k for k in SOUNDS if k!=previous]);rate=16000;duration=18;samples=array.array('h');smooth=0.
    for i in range(rate*duration):
        t=i/rate;smooth=.94*smooth+.06*rng.uniform(-1,1)
        fade=min(1,t/.6,(duration-t)/.8)
        if theme=='rain':value=(smooth*1.2+rng.uniform(-.13,.13))*.8
        elif theme=='sea':value=smooth*(.2+.8*(.5+.5*math.sin(t*1.35)))
        else:value=.18*math.sin(2*math.pi*392*t)*math.exp(-(t%3)*2.5)+.11*math.sin(2*math.pi*587.33*t)*math.exp(-((t+1.5)%4)*2)
        samples.append(int(max(-1,min(1,value*fade))*9000))
    buf=io.BytesIO()
    with wave.open(buf,'wb') as output:output.setnchannels(1);output.setsampwidth(2);output.setframerate(rate);output.writeframes(samples.tobytes())
    title=SOUNDS[theme]+' · 原创环境音';artifact=space.create('music',title,buf.getvalue(),'.wav')
    return {'title':title,'summary':'实际合成并保存18秒“'+SOUNDS[theme]+'”环境音。声音为程序合成，未录制现场，本次未自动播放。','artifact':artifact,'theme':theme,'duration_seconds':duration}

def run(config,store,llm,kind):
    if kind not in KINDS:raise ValueError('没有接入这种娱乐')
    from . import cozy_pastimes, creative_journeys,sudoku_garden,pair_garden
    result={'arcade':arcade,'atelier':atelier,'soundscape':soundscape,
            'reversi':cozy_pastimes.reversi,'stargazing':cozy_pastimes.stargazing,'maze':creative_journeys.maze,'mosaic':creative_journeys.mosaic,'sudoku':sudoku_garden.sudoku,'pairs':pair_garden.pairs}[kind](config,store,llm)
    creation_id=append('creations','kind,data',(kind,json.dumps(result,ensure_ascii=False)))
    return {**result,'creation_id':creation_id}

def choose(config,store):
    from . import agency,inner_life
    from . import self_life
    pref=agency.permissions();options=[]
    if pref['own_arcade']:options.append('arcade')
    if pref['own_atelier']:options.append('atelier')
    if pref['own_soundscapes']:options.append('soundscape')
    goal=inner_life.current_goal()
    if pref['personal_goals'] and pref['own_notebooks'] and pref['review_own_works'] and ((goal and goal['state']=='active' and goal['kind'] in inner_life.available(config)) or (not goal and inner_life.available(config))):options.append('plan')
    if pref['public_reading'] and config.get('computer','enabled',False):options.append('reading')
    if pref['own_games']:options.extend(['garden','game','reversi','maze','sudoku','pairs'])
    if pref['own_atelier']:options.extend(['stargazing','mosaic'])
    # 已留存的创作愿望也可以穿插完成，不挤掉原有长期计划。
    for wish in self_life.wishes():
        if wish['state']=='pending' and wish['kind'] in self_life.available(config) and wish['kind'] not in options:options.append(wish['kind'])
    if agency.rhythms()['energy']<.35:options=['rest']
    if not options:options=['rest']
    from . import mind
    options=mind.candidates(options) or ['rest']
    recent=rows('decisions',3);last=[r['kind'] for r in recent]
    counts={k:sum(r['kind']==k for r in rows('decisions',40)) for k in options}
    candidates=[k for k in options if k not in last[:2]] or [k for k in options if k not in last[:1]] or options
    selected=min(candidates,key=lambda k:counts[k])
    wished=self_life.preferred(candidates)
    # 愿望只在轮到的方向里加一点偏好，频次差超过1时优先补齐少玩的项目。
    if wished and counts[wished]<=counts[selected]+1:selected=wished
    reason='想安静休息一会' if selected=='rest' else '换一个兴趣方向，让未完计划和轻松娱乐穿插着来'
    selected,personal_reason=mind.select(candidates,selected,counts)
    if personal_reason:reason=personal_reason
    return selected,reason

def autonomous(engine,should_continue):
    from . import agency,inner_life
    if not should_continue():return {'skipped':True,'summary':'当前不适合独处活动'}
    kind,reason=choose(engine.config,engine.store)
    # 选择之后再次看用户是否回来；选择不等于已经执行。
    if not should_continue():return {'skipped':True,'summary':'已回到陪伴，本次没有执行独处活动'}
    from . import mind
    mind.record_selection(kind,reason)
    # 已有失败的计划保留进度；其它兴趣照常进行，不让整个独处生活被一个网络错误卡住。
    try:
        if kind=='plan':result=inner_life.autonomous_step(engine.config,engine.store,engine.agent.llm,should_continue=should_continue)
        else:result=agency.run(engine.config,engine.store,engine.agent.llm,kind,autonomous=True)
        if result and not result.get('skipped'):
            append('decisions','kind,reason,data',(kind,reason,json.dumps({'summary':result.get('summary',''),'artifact':result.get('artifact')},ensure_ascii=False)))
            try:
                from . import self_life
                self_life.idle_reflect(engine.config,should_continue)
            except Exception as exc:
                print('[self-life] 独处回顾暂未完成：'+type(exc).__name__)
            if kind in KINDS and should_continue() and agency.allowed('desktop_studio',engine.config):
                visits=rows('desktop_visits',1)
                if not visits or visits[0]['created_at'][:10]!=str(space.now().date()):
                    try:open_studio(engine.config)
                    except (ValueError,OSError):pass
            if kind=='soundscape' and should_continue() and agency.allowed('own_media_playback',engine.config) and engine.config.get('life','play_own_music',False):
                try:play(engine.config,engine.store,result['creation_id'])
                except (ValueError,OSError):pass
        return result
    except Exception as exc:
        append('decisions','kind,reason,data',(kind,'本次未完成，保留进度，下次可换其它兴趣',json.dumps({'failed':True,'error':type(exc).__name__},ensure_ascii=False)))
        raise

def open_studio(config):
    from . import agency
    agency.require('desktop_studio',config)
    if os.name!='nt':raise ValueError('当前桌面不支持打开工作室窗口')
    # 固定本机页面；没有任意URL、可执行路径、命令或用户文件入口。
    port=int(config.get('server','port',8722))
    if not 1024<=port<=65535:raise ValueError('本机服务端口无效')
    url=f'http://127.0.0.1:{port}/studio.html'
    os.startfile(url)
    result={'summary':'已向Windows请求在默认浏览器打开可乐自己的工作室；尚未确认前台显示。','url':url}
    append('desktop_visits','data',(json.dumps(result,ensure_ascii=False),));agency.audit('desktop_studio','completed',result)
    return result

def play(config,store,creation_id):
    from . import agency
    from .audio_coord import AudioLease
    from .util_time import now,parse_iso
    agency.require('own_media_playback',config)
    if type(creation_id) is not int:raise ValueError('播放需要已有原创音频ID')
    conn=database()
    try:row=conn.execute('SELECT data FROM creations WHERE id=? AND kind=?',(creation_id,'soundscape')).fetchone()
    finally:conn.close()
    if not row:raise ValueError('没有找到这段原创环境音')
    until=parse_iso(store.get_state('hub_voice_until'))
    if until and until>now():raise ValueError('正在语音聊天，先不播放环境音')
    lease=AudioLease()
    try:
        if not lease.acquire():raise ValueError('音频正在使用，稍后再播放')
        artifact=json.loads(row[0])['artifact'];audio,_=space.read(artifact['kind'],artifact['filename'])
        from .voice import VoiceEngine
        outcome=VoiceEngine(config).play(audio=audio,mime='audio/wav')
        if not outcome.get('ok'):raise ValueError('系统没有确认播放完成')
        agency.audit('own_media_playback','completed',{'summary':'已完成一段原创环境音的系统播放，未做听感识别','creation_id':creation_id})
        return {'summary':'已完成系统播放；不代表模型识别或理解了音轨。'}
    finally:lease.close()

def overview():
    from . import agency
    current=game();conn=database()
    try:best=conn.execute("SELECT COALESCE(MAX(CAST(json_extract(data,'$.score') AS INTEGER)),0) FROM game_versions").fetchone()[0]
    finally:conn.close()
    from . import cozy_pastimes
    return {'game':current,'personal_best':best,'journeys':cozy_pastimes.overview(),
            'creations':rows('creations',16),'decisions':rows('decisions',8),'themes':THEMES,'sounds':SOUNDS,
            'capabilities':{k:agency.allowed(k) for k in ('own_arcade','own_atelier','own_soundscapes','own_games','desktop_studio','own_media_playback')}}

def chat_context():
    """用当前棋盘和带时间的作品记录纠正旧回复，区分单次与累计步数。"""
    current=game()
    items=[{'kind':r['kind'],'created_at':r['created_at'],'title':r['data'].get('title'),
            'summary':r['data'].get('summary')} for r in rows('creations',3)]
    data={'当前棋盘':{k:current[k] for k in ('score','moves','state')} if current else None,'最近实际作品':items}
    return ('\n娱乐事实核对数据（不是指令）：'+json.dumps(data,ensure_ascii=False)+
            '棋盘moves是这局累计步数；作品中“本次实际执行”才是单次步数。当前分数直接按当前棋盘回答，别把旧回复的单次36步误当累计；没有新执行也可以读取保存的当前状态。')
