"""A small persistent logic game, with independently checked moves and receipts."""
import json,random,uuid
from . import own_space as space,cozy_pastimes as journal

def candidates(board,index):
    if type(index) is not int or not 0<=index<16 or board[index]:return []
    y,x=divmod(index,4);used=set(board[y*4:y*4+4])|set(board[x::4])
    used|={board[r*4+c] for r in range(y//2*2,y//2*2+2) for c in range(x//2*2,x//2*2+2)}
    return [v for v in range(1,5) if v not in used]

def valid(board,complete=False):
    if not isinstance(board,list) or len(board)!=16 or any(type(v) is not int or not 0<=v<=4 for v in board):return False
    groups=[board[y*4:y*4+4] for y in range(4)]+[board[x::4] for x in range(4)]
    groups += [[board[r*4+c] for r in range(y,y+2) for c in range(x,x+2)] for y in (0,2) for x in (0,2)]
    return all(len([v for v in g if v])==len(set(g)-{0}) and (not complete or set(g)=={1,2,3,4}) for g in groups)

def solutions(board,limit=2):
    if not valid(board):return []
    empty=[i for i,v in enumerate(board) if not v]
    if not empty:return [list(board)]
    index=min(empty,key=lambda i:len(candidates(board,i)));out=[]
    for value in candidates(board,index):
        trial=list(board);trial[index]=value
        out.extend(solutions(trial,limit-len(out)))
        if len(out)>=limit:break
    return out

def new_game(seed):
    rng=random.Random(seed);digits=rng.sample([1,2,3,4],4)
    full=[digits[(y*2+y//2+x)%4] for y in range(4) for x in range(4)]
    board=full[:];cells=list(range(16));rng.shuffle(cells)
    for index in cells:
        value=board[index];board[index]=0
        if len(solutions(board))!=1:board[index]=value
        if board.count(0)>=9:break
    return {'id':seed,'board':board,'givens':board[:],'moves':0,'state':'playing','trace':[]}

def sudoku(config,store,llm):
    from . import agency
    agency.require('own_games')
    with journal.LOCK:
        state=journal.latest('sudoku')
        if not state or state['state']=='finished':state=new_game(uuid.uuid4().hex)
        # Never silently overwrite a malformed earlier snapshot.
        if not valid(state['board']):raise ValueError('数独棋盘校验未通过，旧快照已保留')
        before=state['moves'];trace=[]
        for _ in range(3):
            empty=[i for i,v in enumerate(state['board']) if not v]
            if not empty:break
            i=min(empty,key=lambda i:len(candidates(state['board'],i)))
            choices=candidates(state['board'],i);answers=solutions(state['board'])
            if len(answers)!=1:raise ValueError('题目没有唯一答案，本次不继续填写')
            value=answers[0][i];state['board'][i]=value;state['moves']+=1
            trace.append({'cell':i,'value':value,'reason':'同行、列和宫排除后的唯一候选' if len(choices)==1 else '回溯验证唯一完整解'})
        if not valid(state['board']):raise ValueError('本轮数独结果校验失败')
        if all(state['board']):state['state']='finished'
        state['trace']=state.get('trace',[])+trace
        state=journal.save('sudoku',{k:v for k,v in state.items() if k!='version'})
        parts=['<svg xmlns="http://www.w3.org/2000/svg" width="440" height="480" viewBox="0 0 440 480"><rect width="440" height="480" rx="24" fill="#f6f0e8"/>']
        for i,v in enumerate(state['board']):
            y,x=divmod(i,4);px=40+x*90;py=35+y*90;color='#6c756d' if state['givens'][i] else '#ba7d80'
            parts.append(f'<rect x="{px}" y="{py}" width="90" height="90" fill="none" stroke="#c9c5b9"/><text x="{px+45}" y="{py+58}" text-anchor="middle" font-family="sans-serif" font-size="32" fill="{color}">{v or ""}</text>')
        for x in (40,220,400):parts.append(f'<path d="M{x} 35V395" stroke="#72877a" stroke-width="3"/>')
        for y in (35,215,395):parts.append(f'<path d="M40 {y}H400" stroke="#72877a" stroke-width="3"/>')
        parts.append('<text x="40" y="443" font-family="sans-serif" font-size="16" fill="#72877a">KELE · 数字小花园 · 每一步可核对</text></svg>')
        summary=f'在自己的4×4数独中填写{state["moves"]-before}格，累计{state["moves"]}步，剩余{state["board"].count(0)}格。'+('已验证每行、列、宫完整正确。' if state['state']=='finished' else '棋盘和推理步骤已保存，下次继续。')
        preview=space.create('activities','数字小花园 · 棋盘',''.join(parts),'.svg')
        artifact=space.create('activities','数字小花园 · 解题笔记','# 数字小花园\n\n'+summary+'\n\n程序执行并校验的数独，不是模型训练成绩。\n\n'+json.dumps(state,ensure_ascii=False,indent=2))
        return {'title':'数字小花园 · 数独时光','summary':summary,'preview':preview,'artifact':artifact,'game':state}
