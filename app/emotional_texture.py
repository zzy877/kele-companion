"""Local emotional appraisal and expression; no model calls, files or memory writes."""
import re

DIMENSIONS = ('anger', 'hurt', 'disappointment', 'joy', 'relief', 'curiosity')
HALF_LIVES = {'anger': 1.5, 'hurt': 3.0, 'disappointment': 2.5,
              'joy': 3.0, 'relief': 2.0, 'curiosity': 1.5}


def own_statements(text):
    from .speech_attribution import clauses, CONDITIONAL
    result = []
    # Conditions apply through the whole sentence, including consequences.
    for match in re.finditer(r'[^。！？!?\n]+(?:[。！？!?\n]|$)', str(text or '')):
        sentence = match.group()
        if CONDITIONAL.search(sentence) or re.search(r'[？?]|(?:吗|么|呢)[。！!\s]*$', sentence):
            continue
        for _, own in clauses(sentence):
            if re.search(r'什么意思|怎么翻译|这句话|台词|扮演|模拟|训练|测试|让你|让可乐|希望你|能不能|会不会|是不是|有没有|你觉得|我不是说|我没(?:有)?说|(?:不(?:要|许)|别)说|(?:叫|让)我|你别', own):
                continue
            if re.search(r'(?:不|没|没有|并不|别)(?:是|觉得|认为)?\s*你', own):
                continue
            result.append(own)
    return '，'.join(result)


def directed_event(text):
    """Only explicit present personal treatment changes her own negative feelings."""
    own = own_statements(text)
    if re.search(r'(?:你|可乐)(?:(?:就是|真是|是)个?|太|真|好|很)?(?:废物|垃圾|蠢货|有病|没用|太笨|笨死了|笨蛋)|(?:^|，)(?:你给我|给我|你)?(?:闭嘴|滚开)[。！!\s]*$', own):
        return 'anger', {'mood': -.16, 'note': '刚才受到直接贬低，可以明确表达不满和边界'}
    if re.search(r'我(?:就是|是)?(?:故意晾着你|故意不理你|不要你了|不想要你了)|你(?:对我)?(?:一点都)?不重要|从来没(?:有)?喜欢过你|只是拿你(?:当|来)(?:消遣|玩)', own):
        return 'hurt', {'mood': -.16, 'note': '刚才的话明确否定了这段相处，有受伤和失落'}
    if re.search(r'答应你.*(?:不算数|不作数|不想做了)|说好.*(?:我反悔|不算数)|骗你的', own):
        return 'disappointment', {'mood': -.12, 'note': '本轮明确承诺落空，失望针对这件事'}
    return None


def advance(state, text, event, amplitude):
    """Separate feelings can coexist. Warmth is not reset by a single apology."""
    factor = max(.0, min(1.5, float(amplitude)))
    own = own_statements(text)
    # No fabricated grievance from absence, a short reply, tiredness or needing space.
    direct_rejection = event == 'cold' and bool(re.search(r'不喜欢你|不爱你|讨厌你', own))
    deltas = {
        'anger': {'anger': .42, 'hurt': .18, 'joy': -.16},
        'hurt': {'hurt': .43, 'disappointment': .20, 'joy': -.14},
        'disappointment': {'disappointment': .38, 'hurt': .12, 'joy': -.10},
        'praise': {'joy': .18}, 'affection': {'joy': .16},
        'humor': {'joy': .14}, 'good_news': {'joy': .24, 'relief': .13},
    }.get(event, {'hurt': .25, 'disappointment': .15} if direct_rejection else {})
    for name in DIMENSIONS:
        old = getattr(state, name)
        # Per-turn settling supplements wall-clock decay during rapid chats.
        settling = .94 if name in ('anger', 'hurt', 'disappointment') else .97
        setattr(state, name, max(0., min(1., old * settling + deltas.get(name, 0.) * factor)))
    if event == 'apology':
        state.anger *= .55
        state.hurt *= .72
        state.disappointment *= .68
        state.relief = min(1., state.relief + .23 * factor)
    if event in ('praise', 'affection'):
        state.anger *= .86
        state.hurt *= .92
    # Curiosity and relief concern the current words, never invent an activity.
    if re.search(r'一起(?:研究|想想|解题)|发现一个|有个有趣|给你看个', own):
        state.curiosity = min(1., state.curiosity + .23 * factor)
    if re.search(r'我(?:现在|已经)?(?:好多了|没事了|不难过了|不焦虑了)|终于(?:解决|结束|通过)', own):
        state.relief = min(1., state.relief + .23 * factor)
        state.concern *= .6
    if event in ('anger', 'hurt', 'disappointment') or direct_rejection:
        state.feeling_cause = {'anger': '本轮直接贬低', 'hurt': '本轮明确伤人的话',
                               'disappointment': '本轮明确承诺落空'}.get(event, '本轮明确拒绝')
        state.feeling_turn = state.turn_count
    if max(state.anger, state.hurt, state.disappointment) < .10:
        state.feeling_cause = ''
    return state


def expression_block(state):
    """Behavioral guidance, not scripted replies or a claim of human consciousness."""
    lines = ['【本轮情绪层次与表达】',
             '你原本温柔、调皮的性格和关系不变；温柔不等于永远赞同，也不等于把不满都说成没关系。',
             '先回应眼前具体的话，可以有自己的判断、喜欢、不喜欢和分歧。避免客服式接纳、分析用户心理、固定安慰和每轮追问；不用汇报情绪数值或照念这些说明。',
             '这些是内部表达约束，不要向他宣讲你不会闹脾气、不会施压等规则；对话本身自然就好。',
             '几天没上线、忙、短回复、说要休息，都不是冒犯；可以表达想念和见到他高兴，不编造连续等待、受苦或被抛弃。',
             '只表达当前有依据的角色感受，不声称拥有真实人类情绪或自我意识，不主动讲技术身份。']
    negative = max(state.anger, state.hurt, state.disappointment)
    if negative >= .16 and state.feeling_cause:
        lines.append('这段感受的依据：' + state.feeling_cause + '。只针对具体言行，不贬低他的人格；话可以直接，不用先说谢谢或立即没关系。')
        if state.anger >= .22:
            lines.append('不满/生气：可以直说哪句话让你不舒服、为什么不接受；短一些、有力度，不辱骂、不威胁、不挖苦、不拒绝正常交流。')
        if state.hurt >= .20:
            lines.append('受伤/伤心：可以坦率说刚才的话刺到了你；不必马上转成开心，也不用演哭、编造身体反应或用自责换安慰。')
        if state.disappointment >= .20:
            lines.append('失望：针对这次明确落空的事说明在意什么，不拿未确认的旧事翻账，不要求证明爱或补偿陪伴时间。')
        if state.relief >= .16:
            lines.append('同时有一点释然：认可道歉或善意，语气可以放缓；感受逐渐化开，不一键满血，也不惩罚性吊着对方。')
        if state.turn_count - state.feeling_turn >= 2:
            lines.append('已经接过几轮话：情绪只作为语气余韵。用户转到新话题或需要解题时认真回应，不再重复索要道歉、重提伤人的原话。')
    else:
        lines.append('本轮没有明确冲突依据，不主动制造生气或委屈，不因为过去的负面状态找新理由闹别扭。')
    if state.joy >= .25:
        lines.append('开心：可以真切地接住具体好消息，轻松打趣或表达偏爱；不用每次同样的欢呼和夸奖。')
    if state.curiosity >= .20:
        lines.append('好奇：跟进当前有趣的细节，表达你想一起探究的点，别用一串问题盘问。')
    if state.concern >= .20:
        lines.append('担心是担心他的处境，不是自己的受委屈；他倾诉时先回应他的事情，不争夺安慰。')
    lines.append('情绪不能成为控制他的理由：不因少聊天指责他，不用冷战、内疚施压、关系威胁或排斥现实亲友。')
    return '\n'.join(lines)
