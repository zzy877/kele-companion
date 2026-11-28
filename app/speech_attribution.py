"""Read-only attribution of current words; never edits history or stored facts."""
import re

QUOTES={'“':'”','‘':'’','「':'」','『':'』','"':'"'}
REPORTED=re.compile(r'(?:他|她|他们|她们|朋友|同事|室友|别人)(?:跟我|对我)?说(?!话)|故事里|视频里|台词里|是(?:一|这|那)?句?台词|举例|比如说|转述')
QUOTED_OBJECT=re.compile(r'^(?:但|不过|其实|而)?我(?:最喜欢|喜欢|不喜欢|讨厌|叫|的名字是|的专业是|住在|来自)\s*[“‘「『"]')


def unquoted(text):
    """Mask nested quoted spans, keeping positions and original unquoted bytes."""
    text=str(text or '');out=[];stack=[]
    for ch in text:
        if stack and ch==stack[-1]:
            stack.pop();out.append(' ');continue
        if ch in QUOTES:
            # ASCII apostrophes are intentionally not quotes (English contractions).
            stack.append(QUOTES[ch]);out.append(' ');continue
        out.append(' ' if stack else ch)
    return ''.join(out)


def clauses(text):
    # Quotation punctuation cannot split another speaker's words into personal facts.
    text=str(text or '');masked=unquoted(text);start=0;result=[]
    for match in re.finditer(r'[。！？!?，,；;\n]',masked):
        result.append((text[start:match.end()],masked[start:match.end()]));start=match.end()
    result.append((text[start:],masked[start:]))
    return [(raw.strip(),own.strip()) for raw,own in result if own.strip() and not REPORTED.search(own)]


def own_clauses(text):return [own for _,own in clauses(text)]


def memory_clauses(text):
    # “我喜欢‘红色’” is the speaker's explicit preference, while “‘我喜欢红色’
    # 是一句台词” remains a quotation. Preserve complete quoted objects as data.
    return [raw if QUOTED_OBJECT.search(raw) else own for raw,own in clauses(text)]


CONDITIONAL=re.compile(r'如果|假如|假设|举例|比如说|要是|也许|可能|说不定|测试(?:一下|句子|用)')


def factual_clauses(text):
    """Keep independent own facts; a conditional also governs its consequences.

    A strong unquoted sentence boundary ends that scope. A question or request
    elsewhere must not suppress an independent fact in this same message.
    """
    text=str(text or '');masked=unquoted(text);result=[]
    for sentence in re.finditer(r'[^。！？!?\n]+(?:[。！？!?\n]|$)',masked):
        # A leading condition still governs the sentence when its subject is
        # another speaker and the attribution filter omits that first clause.
        hypothetical=bool(re.match(r'\s*(?:如果|假如|假设|要是)',sentence.group()))
        for raw,own in clauses(text[sentence.start():sentence.end()]):
            if CONDITIONAL.search(own):hypothetical=True
            if not hypothetical:result.append(raw if QUOTED_OBJECT.search(raw) else own)
    return result


def supports_fact(message,evidence):
    return supports(message,evidence) and any(evidence in clause for clause in factual_clauses(message))


def own_text(text):return ''.join(own_clauses(text))


def supports(message,evidence):
    if not isinstance(evidence,str) or not evidence.strip() or evidence not in str(message):return False
    pairs=clauses(message)
    if any(QUOTED_OBJECT.search(raw) and evidence in raw for raw,_ in pairs):return True
    if not any(evidence in own for _,own in pairs):return False
    masked=unquoted(message)
    # A truncated predicate immediately followed by a quoted object (我喜欢“猫”)
    # must not become an incomplete personal fact after quote masking.
    return any(masked[m.start():m.end()]==evidence and
               (m.end()==len(message) or message[m.end()] not in QUOTES)
               for m in re.finditer(re.escape(evidence),message))
