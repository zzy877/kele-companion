"""记忆系统：检索打分、结构化写入、去重、过期策略。"""

from __future__ import annotations

import difflib
import json
import math
import re
from datetime import datetime, timedelta

from . import util_text
from . import speech_attribution as speech
from .llm import REASONING_MIN_BUDGET
from .util_time import as_local_text, now, parse_flexible, parse_iso, CLOCK_RE, clock_parts, DATE_RE, calendar_day

# 重要度基准
IMPORTANCE = {
    "commitment": 0.85,
    "profile": 0.8,
    "preference": 0.7,
    "emotion": 0.6,
    "event": 0.55,
    "temporary": 0.35,
    "fact": 0.5,
}

# 类型判定规则（顺序即优先级）
TYPE_RULES: list[tuple[str, list[str]]] = [
    ("commitment", ["明天", "后天", "下周", "下个月", "约好", "约定", "说好", "定在",
                     "面试", "考试", "答辩", "截止", "deadline", "报名", "开会", "会议",
                     "要去", "得去", "必须去", "交作业", "交报告"]),
    # 前两条要排在 temporary 前面：这些说法描述的是稳定习惯，不是短期状态
    ("preference", ["喜欢", "最爱", "讨厌", "不喜欢", "不吃", "爱吃", "忌口", "过敏",
                     "偏好", "受不了", "特别爱", "习惯用", "从来不"]),
    ("preference", ["一般", "通常", "习惯", "平时", "每天", "老是", "总是", "都是"]),
    ("temporary", ["今天", "最近", "这两天", "正在", "有点", "感冒", "发烧", "加班",
                    "熬夜", "还没睡", "失眠", "忙", "累", "困", "头痛", "赶"]),
    ("emotion", ["开心", "难过", "委屈", "烦", "焦虑", "压力", "生气", "沮丧",
                  "高兴", "兴奋", "emo", "心态", "崩了"]),
    ("event", ["昨天", "上次", "刚才", "吃了", "去了", "见了", "看了", "做了",
                "开了", "玩了", "买了", "收到了", "完成了", "考完"]),
    ("profile", ["我叫", "我是", "我住", "我在", "我的名字", "我今年", "我生日",
                  "我的专业", "我的工作", "我在读", "我养", "我的猫", "我的狗"]),
]

# 中文里逗号就常常隔开两件事，逗号和句末标点都要能切
SEGMENT_SPLIT = re.compile(r"[。！？!?；;\n]+|[，,、]+")

# 纯附和，例如"哈哈好的""嗯嗯知道了"
ACK_PATTERN = r"(?:哈哈|呵呵|嘿嘿|嗯+|哦+|呃+|诶+|啊+|好的|好吧|行了|是|对|懂了|知道了|明白|收到|在的)"

NOISE_PATTERNS = [
    re.compile(r"^(嗯+|哦+|好+|行+|哈哈+|在吗|你好|hi|hello|谢谢|好的|诶+)[~!！。.…]*$", re.I),
    # 纯寒暄/称呼，不是值得长期记住的信息
    re.compile(r"^(你好|您好|嗨|哈喽|hi|hello|早上好|中午好|下午好|晚上好|晚安|早安)[啊呀哦啦哈]*[，,、\s]*(小?[\u4e00-\u9fff]{1,4})?[~!！。.…]*$", re.I),
    re.compile(r"^(小?[\u4e00-\u9fff]{1,4})[，,]?(你好|在吗|早上好|晚上好|晚安|在不在)[~!！。.…]*$", re.I),
    # 纯附和，例如"哈哈好的""嗯嗯知道了"
    re.compile(rf"^{ACK_PATTERN}{{1,4}}[~!！。.…]*$"),
    re.compile(r"^\W*$"),
]

TEMP_EXPIRE_HOURS = {"感冒": 72, "发烧": 72, "加班": 36, "熬夜": 24, "失眠": 36,
                     "还没睡": 12, "赶": 48, "忙": 48, "累": 24, "困": 12}


def classify(text: str) -> str:
    for mem_type, hints in TYPE_RULES:
        if any(hint in text for hint in hints):
            return mem_type
    return "fact"


QUESTION_TAIL = re.compile(r"[？?]\s*$")
QUESTION_WORDS = re.compile(r"记得|知道|是不是|怎么办|为什么|能不能|可不可以|好不好|吗|呢")
# 疑问词：出现这些词基本就是在提问，不是在陈述关于自己的事实。
# 踩过的坑："你今天心情怎么样呀"（结尾是"呀"不是问号）被当成了用户信息存下来。
INTERROGATIVES = re.compile(
    r"怎么样|如何|什么|干嘛|干么|多少|几点|哪儿|哪里|哪个|哪些|谁|"
    r"好不好|对不对|行不行|是不是|有没有|想不想|要不要|可以吗|好吗|"
    r"什么时候|怎么回事"
)

# 对 AI 下指令、征求意见的说法，不是关于用户的事实
REQUEST_MARKERS = (
    "帮我", "给我", "替我", "推荐", "说说", "讲讲", "解释", "介绍一下", "告诉我",
    "回答我", "问你", "听听你的", "觉得呢", "怎么样啊", "举个例子", "翻译",
)
# 随口一提的打算，不足以成为长期记忆
CASUAL_PLAN = re.compile(r"完.{0,4}(想|要|准备)|随口|说不定")

HYPOTHETICAL = re.compile(r"假如|假设|举例|比如说|测试(?:一下|句子|用)|如果|要是|也许|可能|说不定")


def event_status(text: str) -> str:
    if re.search(r"还没|尚未|仍未|还未|没去|没吃|取消|不去了|没有去|没有吃|(?:未|没(?:有)?)(?:完成|参加|通过|结束)", text):
        return "not_done"
    if re.search(r"打算|准备|计划|想约|想去|想吃|要去|明天|后天|下周|下个月|约好", text):
        return "planned"
    if re.search(r"已经|刚刚|刚才|昨天|吃了|去了|玩了|完成|通过了|结束了", text):
        return "happened"
    return ""


def looks_like_request(text: str) -> bool:
    stripped = (text or "").strip()
    if not stripped:
        return False
    if any(marker in stripped for marker in REQUEST_MARKERS):
        return True
    return bool(CASUAL_PLAN.search(stripped))


def looks_like_question(text: str) -> bool:
    """判断是不是在提问。整句提问时不提取记忆。

    覆盖三种情况：
      1. 带问号："你还记得我不吃什么吗？"
      2. 没打问号的口语提问："你还记得我不吃什么吗"
      3. 有疑问词但用语气词结尾："你今天心情怎么样呀"
    """
    stripped = (text or "").strip()
    if not stripped:
        return False
    if QUESTION_TAIL.search(stripped):
        return True
    if INTERROGATIVES.search(stripped):
        # 有疑问词且不长，就是在问；长句里可能只是提到，放过
        return len(stripped) <= 24
    return len(stripped) <= 12 and stripped.endswith(("吗", "呢"))


def _is_noise(text: str) -> bool:
    stripped = text.strip()
    if len(stripped) < 4:
        return True
    if len(stripped) > 160:
        return True
    return any(p.match(stripped) for p in NOISE_PATTERNS)


COMMITMENT_GRACE = timedelta(hours=3)


def _extract_due_at(text: str, reference_time: datetime | None = None):
    """从文本里看出约定发生的时刻，用于决定这条记忆什么时候可以过期。"""
    now_dt = reference_time or now()
    # A bare numeric range ("明天做3-4份报告") is not a named calendar date.
    date_match=next((m for m in DATE_RE.finditer(text) if m['year'] or '月' in m.group()
                     or CLOCK_RE.match(text[m.end():].lstrip(' T'))),None)
    named_day=calendar_day(date_match,now_dt) if date_match else None
    if date_match and named_day is None:return None
    day_offset = None
    for word, offset in (("大后天", 3), ("后天", 2), ("明天", 1), ("今天", 0)):
        if word in text:
            day_offset = offset
            break
    clock = None
    match = CLOCK_RE.search(text)
    carry=0
    if match:
        parsed=clock_parts(match.group())
        if parsed is None:return None
        hour,minute,_,carry=parsed;clock=(hour,minute)
    # A deadline with only a named date lasts through that day. Defaulting it
    # to a morning appointment can expire a still-pending evening task at noon.
    default_clock=(23,59) if re.search(r'截止|到期|最晚|提交|交(?:作业|报告|论文)|必须.{0,12}(?:完成|做完)',text) else (9,0)
    if date_match:
        hour,minute=clock or default_clock
        return datetime.combine(named_day+timedelta(days=carry),datetime.min.time(),tzinfo=now_dt.tzinfo).replace(hour=hour,minute=minute)
    if day_offset is None and clock is None:
        return None
    # 相对日期以原消息的时间为准，后台提取跨过午夜也不会算错。
    if day_offset is not None:
        hour, minute = clock or default_clock
        return (now_dt + timedelta(days=day_offset+carry)).replace(
            hour=hour, minute=minute, second=0, microsecond=0)
    base = now_dt.replace(second=0, microsecond=0)
    if clock is None:
        return base.replace(hour=9, minute=0)
    candidate = (base+timedelta(days=carry)).replace(hour=clock[0], minute=clock[1])
    if candidate < base:
        candidate += timedelta(days=1)
    return candidate


def _expiry_for(mem_type: str, text: str, reference_time: datetime | None = None):
    moment = reference_time or now()
    if mem_type == "temporary":
        for word, hours in TEMP_EXPIRE_HOURS.items():
            if word in text:
                return moment + timedelta(hours=hours)
        return moment + timedelta(days=2)
    if mem_type == "commitment":
        due = _extract_due_at(text, moment)
        if due:
            # 关键是"几点过期"不能依赖计算时刻，否则同一件事会算出不同的过期时间
            return due + COMMITMENT_GRACE
        return moment + timedelta(days=30)
    return None


def candidate_sentences(message: str) -> list[str]:
    """把一句话拆成若干条候选记忆。中文逗号也算分隔符，提问一律排除。"""
    out: list[str] = []
    chunks=[]
    for clause in speech.factual_clauses(message):
        chunks.extend([clause.rstrip('。！？!?，,；;\n')] if speech.QUOTED_OBJECT.search(clause) else SEGMENT_SPLIT.split(clause))
    for chunk in chunks:
        chunk = (chunk or "").strip()
        if not chunk:
            continue
        if _is_noise(chunk):
            continue
        if len(chunk) > 60:
            # 没有标点的长句，按长度切一段，避免整段塞进记忆
            chunk = chunk[:60]
        out.append(chunk)
    return out[:8]


def _eligible_facts(message):
    return [clause for clause in speech.factual_clauses(message)
            if not (HYPOTHETICAL.search(clause) or looks_like_question(clause) or looks_like_request(clause))]


def _supports_fact(message,evidence):
    if not speech.supports_fact(message,evidence):return False
    for clause in _eligible_facts(message):
        for match in re.finditer(re.escape(evidence),clause):
            # An exact substring can still have dropped the immediately
            # preceding negation: 不喜欢抹茶 -> 喜欢抹茶 is not evidence.
            if not re.search(r'(?:并非|并不|不是|没有|尚未|还没|从不|不再|未曾|未|没|不)(?:太|怎么|很|再|那么)?\s*$',clause[:match.start()]):
                return True
    return False


def _simple_claims(text):
    """Narrow checks for opposite statements using the same verb and object."""
    text=re.sub(r'[“”‘’「」『』"\s]','',str(text))
    pattern=(r'(?:用户(?:本人)?|本人|我)(?:其实|一直|现在|平时)?'
             r'(?P<negative>并非|并不|不是|没有|尚未|还没|从不|不再|未曾|未|没|不)?'
             r'(?:太|怎么|很|最|特别|比较|那么)?'
             r'(?P<verb>喜欢|讨厌|住在|吃|喝|养|爱)(?P<object>[^。！？!?，,；;\n]{1,60})')
    return {(m['verb'],m['object']):bool(m['negative']) for m in re.finditer(pattern,text)}


def _claims_compatible(content,evidence):
    status=event_status(evidence);claimed=event_status(content)
    if status in {'planned','not_done'} and (claimed=='happened' or re.search(r'已经|去了|吃了|玩了|完成了',content)):
        return False
    original=_simple_claims(evidence);proposed=_simple_claims(content)
    return all(original[key]==proposed[key] for key in original.keys() & proposed.keys())


def heuristic_extract(message: str, reference_time: datetime | None = None) -> list[dict]:
    # 提问和指令都不是关于用户的事实（"还记得我不吃什么吗""帮我推荐个思路"）
    results: list[dict] = []
    for sentence in candidate_sentences(message):
        if (not _supports_fact(message,sentence) or HYPOTHETICAL.search(sentence) or looks_like_question(sentence)
                or looks_like_request(sentence)):
            continue
        mem_type = classify(sentence)
        # 没有明确个人信息时留给模型判断，不把每一句话都当作事实。
        if mem_type == "fact" and not re.search(r"我(?:的|有|用|买|养)|用户", sentence):
            continue
        expires = _expiry_for(mem_type, sentence, reference_time)
        confidence = 0.85 if mem_type in ("profile", "preference", "commitment") else 0.7
        results.append({
            "type": mem_type,
            "content": sentence,
            "importance": IMPORTANCE.get(mem_type, 0.5),
            "confidence": confidence,
            "expires_at": expires.isoformat(timespec="seconds") if expires else None,
            "evidence": sentence,
            "event_status": event_status(sentence),
        })
    return results


EXTRACT_PROMPT = """你是记忆提取器。从用户这句话里提取值得长期记住的信息，输出 JSON 数组。

允许的类型：
- profile：身份资料（名字、称呼、职业、所在城市、生日、宠物）
- preference：稳定的喜好/厌恶/习惯
- commitment：约定、计划、考试、面试、截止日期
- event：已经发生的事
- emotion：明显的情绪状态
- temporary：短期状态（生病、加班、熬夜），会过期
- fact：其他客观事实

规则：
- 只提取关于用户本人的稳定信息，忽略寒暄、提问、对 AI 的称呼。
- 用户在向你提问或下指令时（"你还记得我不吃什么吗""帮我推荐个思路""说说你的看法"），不要提取任何记忆。
- 随口一说的打算不算记忆（"面试完想去吃顿好的"），但明确的约定要记（"明天上午9点面试"）。
- 每条 content 用第三人称转述成一句完整的话，例如"用户不喜欢香菜"。同一件事只用一种说法，不要重复输出。
- 没有值得记的就返回 []。
- importance 0~1，confidence 0~1。
- temporary 类型必须给 expires_hours（小时数）；commitment 若有明确时间给 due_at（ISO 本地时间）。
- 每条必须给 evidence，逐字引用用户消息里支持这条信息的原文，不得改写或补字。
- 不从问题、假设、例子、测试句子中推断事实；不推断朋友的性别、身份或关系。
- 区分打算做、还没做、已经做过，保留原话的不确定性。绝不能把计划转述成已发生。

只输出 JSON 数组，不要任何解释、不要 markdown 代码块。

用户消息：
"""


def _parse_llm_json(text: str, reference_time: datetime | None = None) -> list[dict] | None:
    if not text:
        return None
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?|```$", "", cleaned, flags=re.MULTILINE).strip()
    start, end = cleaned.find("["), cleaned.rfind("]")
    if start == -1 or end == -1:
        return None
    try:
        data = json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(data, list):
        return None
    out = []
    for item in data:
        if not isinstance(item, dict):
            continue
        if not isinstance(item.get('content'),str):continue
        content = item['content'].strip()
        if not content:
            continue
        mem_type = item.get('type')
        mem_type = mem_type if isinstance(mem_type,str) and mem_type in IMPORTANCE else 'fact'
        item={**item,'type':mem_type}
        try:
            importance = float(item.get('importance',IMPORTANCE.get(mem_type,0.5)))
            confidence = float(item.get('confidence',0.8))
            if not math.isfinite(importance) or not math.isfinite(confidence):continue
            importance=max(0.0,min(1.0,importance));confidence=max(0.0,min(1.0,confidence))
        except (TypeError, ValueError, OverflowError):
            continue
        out.append({
            "type": mem_type,
            "content": content,
            "importance": importance,
            "confidence": confidence,
            "expires_at": _llm_expiry(item, reference_time),
            "evidence": str(item.get("evidence") or "").strip(),
        })
    return out


def _llm_expiry(item: dict, reference_time: datetime | None = None) -> str | None:
    """把模型给的 due_at / expires_hours 变成合理的过期时间。

    模型偶尔会算错日期（真的遇到过给出过去的时间），
    所以这里的规则是：**只接受未来 10 分钟以外的时间**，其它一律丢弃。
    """
    moment = reference_time or now()
    evidence = str(item.get("evidence") or "")
    if item.get("type") == "commitment" and evidence:
        due = _extract_due_at(evidence, moment)
        if due:
            return (due + COMMITMENT_GRACE).isoformat(timespec="seconds")
    floor = moment + timedelta(minutes=10)
    due_at = item.get("due_at")
    if due_at and item.get('type')=='commitment':
        parsed = parse_flexible(str(due_at))
        if parsed and parsed > floor:
            try:return (parsed + COMMITMENT_GRACE).isoformat(timespec="seconds")
            except OverflowError:pass
    hours = item.get("expires_hours")
    if hours is not None and type(hours) in (str,int,float):
        try:
            value = float(hours)
            if math.isfinite(value) and 0<value<=24*366:
                return (moment + timedelta(hours=value)).isoformat(timespec="seconds")
        except (TypeError, ValueError, OverflowError):pass
    fallback=_expiry_for(item.get('type'),evidence,moment) if evidence else None
    return fallback.isoformat(timespec='seconds') if fallback else None


def llm_extract(llm, message: str, reference_time: datetime | None = None) -> list[dict] | None:
    if not llm or not getattr(llm, "available", False):
        return None
    facts=_eligible_facts(message)
    if not facts:
        return []
    try:
        text = llm.complete(
            messages=[
                {"role": "system", "content": EXTRACT_PROMPT + "\n原消息时间：" +
                 as_local_text(reference_time or now())},
                {"role": "user", "content": '\n'.join(facts)},
            ],
            temperature=0.1,
            # 提取结果本身很短，但推理模型要先思考 ——
            # 原来给 1200，实测出现过"思考吃光额度、正文为空"。
            max_tokens=REASONING_MIN_BUDGET * 2,
        )
    except Exception as exc:  # 提取失败不能影响聊天
        print(f"[memory] LLM 提取失败：{type(exc).__name__}: {exc}")
        return None
    parsed = _parse_llm_json(text, reference_time)
    if parsed is None:
        return None
    grounded = []
    for item in parsed:
        evidence = item["evidence"]
        if (not _supports_fact(message,evidence) or HYPOTHETICAL.search(evidence)
                or looks_like_question(evidence) or looks_like_request(evidence)):
            continue
        # 模型的结论还必须与原话的时间状态一致。
        status = event_status(evidence)
        if not _claims_compatible(item['content'],evidence):
            continue
        if status == "planned" and item["type"] == "event":
            item["type"] = "commitment"
            item['expires_at']=_llm_expiry(item,reference_time)
        item["event_status"] = status
        grounded.append(item)
    return grounded


def _fuzzy_same(a: str, b: str, threshold: float = 0.85) -> bool:
    return difflib.SequenceMatcher(None, util_text.normalize(a), util_text.normalize(b)).ratio() >= threshold


def remember(store, items: list[dict], source: str = "chat", config=None,
             message_id: int | None = None) -> list[dict]:
    """写入记忆，带批内与库内去重。"""
    if source in {"test", "benchmark", "diagnostic", "shared_story"}:
        return []
    original = store.get_message(message_id) if message_id is not None else None
    if message_id is not None and (not original or original["role"] != "user"
            or original["source"] in {"test", "benchmark", "diagnostic", "shared_story"}):
        return []
    saved: list[dict] = []
    seen: list[str] = []
    if not isinstance(items,(list,tuple)):return []
    for item in items or []:
        if not isinstance(item,dict) or not isinstance(item.get('content'),str):continue
        content = item['content'].strip()
        if _is_noise(content):
            continue
        if original and not _supports_fact(original['content'],item.get('evidence')):
            continue
        if original and not _claims_compatible(content,item['evidence']):continue
        # 双保险：模型偶尔会把"帮我推荐个思路"转述成记忆，这里再过一道
        if looks_like_request(content) or looks_like_question(content):
            continue
        mem_type = item.get("type") or "fact"
        if not isinstance(mem_type,str):continue
        if original and event_status(item['evidence'])=='planned' and mem_type=='event':mem_type='commitment'
        if any(util_text.norm_key(mem_type,content)==util_text.norm_key(mem_type,other) for other in seen):continue
        expires = item.get("expires_at")
        try:
            importance=float(item.get('importance',IMPORTANCE.get(mem_type,0.5)))
            confidence=float(item.get('confidence',0.8))
            if not math.isfinite(importance) or not math.isfinite(confidence):continue
            reference=parse_iso(original['created_at']) if original else now()
            parsed=parse_iso(expires)
            evidence=item.get('evidence') or content
            grounded_due=_extract_due_at(evidence,reference) if mem_type=='commitment' else None
            if grounded_due:expires=(grounded_due+COMMITMENT_GRACE).isoformat(timespec='seconds')
            elif mem_type in {'temporary','commitment'} and (not parsed or parsed<=reference or
                    (mem_type=='temporary' and parsed>reference+timedelta(days=366))):
                expires=_expiry_for(mem_type,evidence,reference).isoformat(timespec='seconds')
            record = store.quoted_memory(message_id, item["evidence"], mem_type) if original else None
            if record is None:
                record = store.upsert_memory(
                    mem_type=mem_type,
                    content=content,
                    importance=importance,
                    confidence=confidence,
                    source=source,
                    expires_at=expires,
                )
            if message_id is not None and item.get("evidence"):
                store.attach_memory_evidence(record["id"], message_id, item["evidence"],
                                             event_status(item['evidence']) if original else item.get("event_status", ""))
                record = store.get_memory(record["id"])
        except Exception as exc:
            print(f"[memory] 写入失败：{type(exc).__name__}: {exc}")
            continue
        seen.append(content)
        saved.append(record)
    return saved


def remember_from_message(store, llm, message: str, source: str = "chat", config=None,
                          message_id: int | None = None,
                          reference_time: datetime | None = None) -> list[dict]:
    """从用户消息中提取并写入记忆，返回写入的记录。"""
    if config is not None and not config.get("memory", "auto_extract", True):
        return []
    if source in {"test", "benchmark", "diagnostic", "shared_story"}:
        return []
    if message_id is not None:
        original=store.get_message(message_id)
        if not original or original['role']!='user' or original['content']!=message or original['source'] in {'test','benchmark','diagnostic','shared_story'}:
            return []
    items = None
    if config is None or config.get("memory", "use_llm_extract", True):
        items = llm_extract(llm, message, reference_time)
    if items is None:
        items = heuristic_extract(message, reference_time)
    return remember(store, items, source=source, config=config, message_id=message_id)


# --------------------------------------------------------------------------
# 检索
# --------------------------------------------------------------------------

def _token_weights(candidates: list[dict]) -> dict[str, float]:
    import math
    from collections import Counter

    doc_freq: Counter[str] = Counter()
    for mem in candidates:
        for token in set(util_text.tokenize(mem.get("content", ""))):
            doc_freq[token] += 1
    total = max(1, len(candidates))
    return {tok: math.log(1 + total / (1 + freq)) + 0.2 for tok, freq in doc_freq.items()}


def _recency_score(stamp: str | None, half_life_days: float = 30.0) -> float:
    dt = parse_iso(stamp)
    if not dt:
        return 0.3
    # 统一时区：老数据可能是 naive，now() 是 aware，直接相减会抛 TypeError
    if dt.tzinfo is None:
        dt = dt.astimezone()
    age_days = max(0.0, (now() - dt).total_seconds() / 86400.0)
    return 0.5 ** (age_days / half_life_days)


_RECALL_FILLERS = {
    '用户', '户的', '户喜', '户不', '我喜', '我不', '我讨', '我的', '你喜', '你的',
    '喜欢', '不喜', '讨厌', '记得', '还记', '你记', '得我', '得你', '记不', '不记',
}


def _recall_tokens(text):
    tokens = set(util_text.tokenize(text))
    return tokens - _RECALL_FILLERS


def temporal_view(memories,context=None):
    """Annotate exact opposite preferences; preserve both immutable originals."""
    result=[dict(m) for m in memories]
    context=result if context is None else context
    for current in result:
        if current.get('type')!='preference':continue
        claims=_simple_claims(''.join(speech.factual_clauses(current.get('content',''))))
        if not claims:continue
        newer=[]
        for other in context:
            if other.get('type')!='preference' or other.get('id')==current.get('id'):continue
            theirs=_simple_claims(''.join(speech.factual_clauses(other.get('content',''))))
            conflict=any(claims[k]!=theirs[k] for k in claims.keys() & theirs.keys())
            a=current.get('message_id');b=other.get('message_id')
            if conflict and type(a) is int and type(b) is int and b>a:newer.append(other)
        if newer:
            latest=max(newer,key=lambda r:r['message_id'])
            current['temporal_note']='历史原话；后续来源消息有相反偏好，不能直接当作当前偏好。'
            current['newer_conflicting_memory_id']=latest['id']
            current['newer_preference_content']=str(latest['content'])[:180]
    return result


def recall(
    store,
    query: str,
    top_k: int = 6,
    min_score: float = 0.12,
    exclude_ids=None,
    min_coverage: float = 0.12,
) -> list[dict]:
    """按相关度检索记忆。打分 = 词覆盖 + 重要度 + 新鲜度 + 类型加成。

    没有任何词重叠的记忆默认不会被"使用"（否则提示词里会塞进不相关的内容）。
    """
    if top_k <= 0:
        return []
    candidates = store.candidates_for_recall()
    if not candidates:
        return []
    exclude = {int(i) for i in (exclude_ids or [])}
    candidates = [m for m in candidates if int(m["id"]) not in exclude]
    if not candidates:
        return []

    raw_tokens = set(util_text.tokenize(query or ""))
    query_tokens = _recall_tokens(query or "")
    # Broad explicit recall ("记得我喜欢什么吗") can still retrieve preferences;
    # ordinary greetings must not pull in unrelated facts on pronouns alone.
    broad_preference = re.fullmatch(
        r'(?:你)?(?:还记得|记不记得|记得)?(?:我|用户)(?:喜欢|讨厌|不喜欢)(?:什么|啥)(?:吗|么)?[？?。!！\s]*', query or '')
    if broad_preference or (not query_tokens and re.search(r'记得|记不记得|记忆', query or '')):
        query_tokens = raw_tokens
    weights = _token_weights(candidates)
    scored: list[dict] = []
    for mem in candidates:
        mem_tokens = set(util_text.tokenize(mem.get("content", "")))
        overlap = [w for t, w in ((t, weights.get(t, 0.2)) for t in query_tokens) if t in mem_tokens]
        if overlap:
            coverage = sum(overlap) / (sum(weights.get(t, 0.2) for t in query_tokens) or 1.0)
        else:
            coverage = 0.0
        type_bonus = 0.06 if mem.get("type") in ("commitment", "profile", "preference") else 0.0
        pinned_bonus = 0.12 if mem.get("pinned") else 0.0
        if mem.get("type") == "temporary":
            type_bonus += 0.08  # 近期状态更容易用上
        score = (
            coverage * 1.0
            + float(mem.get("importance", 0.5)) * 0.35
            + _recency_score(mem.get("updated_at") or mem.get("created_at")) * 0.25
            + type_bonus
            + pinned_bonus
        )
        if coverage < min_coverage and not mem.get("pinned"):
            continue
        scored.append({**mem, "score": round(score, 4), "coverage": round(coverage, 4)})

    scored.sort(key=lambda m: (-m["score"], -float(m.get("importance", 0))))
    picked, seen = [], set()
    for mem in scored:
        key = util_text.norm_key(mem.get('type', ''), mem.get('content', ''))
        if mem['score'] < min_score or key in seen:
            continue
        seen.add(key)
        picked.append(mem)
        if len(picked) >= top_k:
            break
    return temporal_view(picked,candidates)


def recall_summary(store, memories: list[dict]) -> list[dict]:
    return [
        {
            "id": mem["id"],
            "type": mem["type"],
            "content": mem["content"],
            "score": mem.get("score"),
            "created_at": mem.get("created_at"),
        }
        for mem in memories
    ]


def reminders_for_prompt(store, limit: int = 5) -> list[dict]:
    items = store.list_reminders(include_done=False, limit=limit)
    return [r for r in items if parse_iso(r.get("due_at"))]


def memory_line(mem: dict) -> str:
    return f"[{mem.get('type')}] {util_text.clip(mem.get('content', ''), 100)}"


__all__ = [
    "IMPORTANCE", "classify", "heuristic_extract", "llm_extract", "remember",
    "remember_from_message", "recall", "recall_summary", "memory_line",
    "reminders_for_prompt", "candidate_sentences",
]
