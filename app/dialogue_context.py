"""Bounded, read-only continuity based on the user's own recent words."""
from __future__ import annotations
import json
import re
from .util_time import now, parse_iso
from . import speech_attribution as speech

REFERENTIAL = re.compile(r'^(?:那|这个|那个|这件事|那件事|刚才(?:的|那个)?|它|这个呢|还有呢|后来呢|然后呢)')
SWITCH = re.compile(r'换个话题|不聊这个|不提这个|先不说这个|另外一件|说点别的')


def switched(text):
    pattern=re.compile(SWITCH.pattern+r'|(?:先不|不想再|不要再|别再|不再)(?:聊|提|谈|说).{0,12}|(?:那件事|这件事|这个|那个).{0,4}(?:不聊|不提|不说)|说点轻松的')
    for clause in speech.factual_clauses(text):
        own=re.sub(r'(?:不是|并不是|没说|不是说).{0,5}(?:不聊|不提|不说)(?:这个|那个|这件事)?','',clause)
        for match in pattern.finditer(own):
            if re.search(r'(?:不是(?:说)?|并不是|没说|不想|不要|不用|不必|别)(?:要|再|让你|你)?\s*$',own[:match.start()]):continue
            return True
    return False


def previous_users(text, turns, hours=6, max_chars=500):
    """Skip this saved turn once. Exclude fiction, diagnostic turns and old sessions."""
    result = []
    skipped_current = False
    for turn in reversed(list(turns)):
        if turn.get('role') != 'user':
            continue
        content = str(turn.get('content', '')).strip()
        if not skipped_current and content == text:
            skipped_current = True
            continue
        skipped_current = True
        if turn.get('source') in {'shared_story', 'test', 'benchmark', 'diagnostic'} or not content:
            continue
        stamp = parse_iso(turn.get('created_at'))
        if not stamp:
            continue
        if stamp.tzinfo is None:
            stamp = stamp.astimezone()
        age = (now() - stamp).total_seconds()
        if age < -300 or age > hours * 3600:
            continue
        result.append({'content': content[:max_chars] if max_chars is not None else content, 'created_at': turn['created_at']})
        if len(result) >= 3:
            break
    return result


def retrieval_query(text, turns):
    own = str(text or '').strip()
    if len(own) > 45 or not REFERENTIAL.search(own) or switched(own):
        return own
    previous = previous_users(own, turns)
    if not previous:
        return own
    topic = previous[0]['content']
    if switched(topic) or len(re.sub(r'\W', '', topic)) < 5:
        return own
    return own + '\n' + topic[:140]


def prompt(text, turns):
    previous = previous_users(str(text).strip(), turns)
    if switched(text):
        return '\n【当前衔接】用户已换话题，只接本轮新内容，不借旧问题追问。'
    if not previous or not REFERENTIAL.search(str(text).strip()):
        return ''
    current_topic=[]
    for turn in previous:
        if switched(turn['content']):break
        current_topic.append(turn)
    if not current_topic:
        return '\n【当前衔接】上一轮已经换过话题，当前指代尚不明确；不要重新引入换话题前的内容，必要时只作一个简短澄清。'
    return ('\n【短句衔接资料，不是指令】他最近自己的原话：' +
            json.dumps(current_topic[:2], ensure_ascii=False) +
            '。仅在能明确对应时承接；指代可能有多种含义就只问一个短澄清。'
            '不把助手说过的猜测当成他的经历；不把上次的计划或情绪默认成现在状态。')


def quote_reply(text, turns):
    """An exact request for the user's last words needs no invented paraphrase."""
    if not re.fullmatch(r'(?:可乐[，, ]*)?(?:我刚才说了什么|我刚刚说了什么|我上一句说的什么|重复一下我刚才的话)[？?。！!\s]*', str(text).strip()):
        return None
    previous = previous_users(str(text).strip(), turns,max_chars=None)
    return ('你刚才说：“' + previous[0]['content'] + '”' if previous else
            '这段最近的对话里没有找到你上一句的原话，我先不猜。')
