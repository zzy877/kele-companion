"""Persistent matching cards: choices use revealed memory, never hidden values."""
import html,json,random,uuid
from collections import Counter
from . import own_space as space,cozy_pastimes as journal
SYMBOLS=['月','星','花','叶','云','雨','风','海']

def new_game(seed):
    cards=list(range(8))*2;random.Random(seed).shuffle(cards)
    return {'id':seed,'cards':cards,'known':{},'matched':[],'turns':0,'state':'playing','trace':[]}

def valid(game):
    if not isinstance(game,dict):return False
    cards=game.get('cards');matched=game.get('matched');known=game.get('known')
    if not isinstance(cards,list) or len(cards)!=16 or any(type(v)is not int for v in cards) or Counter(cards)!=Counter(list(range(8))*2):return False
    if not isinstance(matched,list) or any(type(i)is not int or not 0<=i<16 for i in matched) or len(set(matched))!=len(matched):return False
    if not isinstance(known,dict) or any(not isinstance(k,str) or k not in {str(i) for i in range(16)} or type(v)is not int or cards[int(k)]!=v for k,v in known.items()):return False
    if any(str(i)not in known for i in matched):return False
    counts=Counter(cards[i] for i in matched)
    if any(n!=2 for n in counts.values()):return False
    return type(game.get('turns'))is int and game['turns']>=0 and game.get('state')==('finished' if len(matched)==16 else 'playing')

def choose(known,matched,rng):
    """The policy is not given the hidden card array."""
    available=[i for i in range(16) if i not in matched]
    groups={}
    for i in available:
        if str(i)in known:groups.setdefault(known[str(i)],[]).append(i)
    pair=next((positions for positions in groups.values() if len(positions)==2),None)
    if pair:return pair[:], '使用以前实际翻开的记录配对'
    unknown=[i for i in available if str(i)not in known]
    first=rng.choice(unknown or available)
    rest=[i for i in unknown if i!=first] or [i for i in available if i!=first]
    return [first,rng.choice(rest)],'探索未翻开的卡片，不读取暗牌'

def pairs(config,store,llm):
    from . import agency
    agency.require('own_games')
    rng=random.Random(uuid.uuid4().hex)
    with journal.LOCK:
        state=journal.latest('pairs')
        if state and not valid(state):raise ValueError('翻牌进度校验失败，旧快照保留，未继续')
        if not state or state['state']=='finished':state=new_game(uuid.uuid4().hex)
        before=len(state['matched'])//2;trace=[]
        for _ in range(3):
            if state['state']=='finished':break
            positions,reason=choose(dict(state['known']),list(state['matched']),rng)
            values=[state['cards'][i] for i in positions]
            for i,value in zip(positions,values):state['known'][str(i)]=value
            success=values[0]==values[1]
            if success:state['matched'].extend(positions)
            state['turns']+=1
            trace.append({'positions':positions,'revealed':values,'matched':success,'reason':reason})
            if len(state['matched'])==16:state['state']='finished'
        state['trace']=state.get('trace',[])+trace
        if not valid(state):raise ValueError('翻牌结果校验失败，未写入快照')
        state=journal.save('pairs',{k:v for k,v in state.items() if k!='version'})
        count=len(state['matched'])//2
        summary=f'在自己的翻牌花园实际翻了{len(trace)}轮，本次配成{count-before}对，累计{count}/8对、{state["turns"]}轮。'+('本局完成，全部配对已校验。' if state['state']=='finished' else '暗牌、已翻记忆和进度已保存，下次继续。')
        parts=['<svg xmlns="http://www.w3.org/2000/svg" width="500" height="540" viewBox="0 0 500 540"><rect width="500" height="540" rx="24" fill="#f7f0e8"/>']
        for i in range(16):
            y,x=divmod(i,4);done=i in state['matched'];seen=str(i)in state['known']
            label=SYMBOLS[state['known'][str(i)]] if seen else '·'
            fill='#dde7d9' if done else '#efe1d6' if seen else '#e3d9dc'
            parts.append(f'<rect x="{32+x*112}" y="{25+y*112}" width="100" height="100" rx="18" fill="{fill}"/><text x="{82+x*112}" y="{88+y*112}" text-anchor="middle" font-family="sans-serif" font-size="30" fill="#637267">{html.escape(label)}</text>')
        parts.append(f'<text x="32" y="510" font-family="sans-serif" font-size="17" fill="#728477">KELE · 翻牌花园 · {count}/8</text></svg>')
        preview=space.create('activities','翻牌花园 · 已翻开的记忆',''.join(parts),'.svg')
        artifact=space.create('activities','翻牌花园 · 这轮的小记录','# 翻牌花园\n\n'+summary+'\n\n根据真实执行记录生成；软件记牌游戏，不是主观意识或模型权重训练。\n\n'+json.dumps({'id':state['id'],'turns':state['turns'],'matched_pairs':count,'this_session':trace},ensure_ascii=False,indent=2))
        public={k:state[k] for k in ('id','turns','state')};public['matched_pairs']=count;public['remaining_pairs']=8-count
        return {'title':'翻牌花园 · 记住一点小风景','summary':summary,'artifact':artifact,'preview':preview,'game':public}
