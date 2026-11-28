"""时间与时区工具：统一使用带时区的 ISO 字符串存储。"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone

ISO_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?$")
DATE_RE=re.compile(r'(?<!\d)(?:(?P<year>\d{4})\s*(?:年|[-/])\s*)?'
    r'(?P<month>\d{1,2})\s*(?:月|[-/])\s*(?P<day>\d{1,2})(?:日|号)?(?!\d)')
CLOCK_RE=re.compile(r'(?P<period>凌晨|早上|上午|中午|下午|傍晚|晚上)?\s*'
    r'(?P<hour>\d{1,3}|[零〇一二两三四五六七八九十]{1,3})\s*[:：点时]\s*'
    r'(?:(?P<fraction>半|一刻|三刻)|(?P<minute>\d{1,3}|[零〇一二两三四五六七八九十]{1,3})(?:分)?)?')


def now() -> datetime:
    return datetime.now().astimezone()


def iso(dt: datetime | None = None) -> str:
    return (dt or now()).isoformat(timespec="seconds")


def parse_iso(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(str(text).strip())
    except ValueError:
        m = ISO_RE.match(str(text).strip())
        if not m:
            return None
        y, mo, d, h, mi, s = m.groups()
        try:
            dt = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s or 0))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=now().tzinfo)
    return dt


def parse_flexible(text: str | None) -> datetime | None:
    """解析用户输入：ISO、'今天 20:30'、'明天 08:00'、'2025-06-01 09:00'。"""
    if not text:
        return None
    raw = str(text).strip()
    dt = parse_iso(raw)
    if dt:
        return dt
    base = now()
    date_match=DATE_RE.match(raw)
    if date_match:
        day=calendar_day(date_match,base)
        rest=raw[date_match.end():].strip().lstrip('T').strip()
        parsed=clock_parts(rest) if rest else (0,0,0,0)
        if day is None or parsed is None:return None
        h,mi,s,carry=parsed
        return datetime.combine(day+timedelta(days=carry),time(h,mi,s),tzinfo=base.tzinfo)
    for prefix, delta in (("今天", 0), ("明天", 1), ("后天", 2), ("大后天", 3)):
        if raw.startswith(prefix):
            rest = raw[len(prefix):].strip()
            parsed = clock_parts(rest)
            if parsed:
                h, mi, s, carry = parsed
                day = date.fromordinal(base.date().toordinal() + delta + carry)
                return datetime.combine(day, time(h, mi, s), tzinfo=base.tzinfo)
    parsed = clock_parts(raw)
    if parsed:
        h, mi, s, carry = parsed
        candidate = datetime.combine(base.date()+timedelta(days=carry), time(h, mi, s), tzinfo=base.tzinfo)
        if candidate < base:
            candidate += timedelta(days=1)
        return candidate
    for fmt in ("%Y/%m/%d %H:%M", "%Y-%m-%d", "%m-%d %H:%M", "%m/%d %H:%M"):
        try:
            # Supply the year before parsing so Feb 29 is validated in this
            # year's calendar rather than strptime's implicit year 1900.
            value=datetime.strptime(str(base.year)+'-'+raw,'%Y-'+fmt) if '%Y' not in fmt else datetime.strptime(raw,fmt)
            return value.replace(tzinfo=base.tzinfo)
        except ValueError:
            continue
    return None


def calendar_day(match,reference):
    """Validate named dates; yearless dates use their next calendar occurrence."""
    month,day=int(match['month']),int(match['day'])
    if match['year']:
        try:return date(int(match['year']),month,day)
        except ValueError:return None
    for year in range(reference.year,min(9999,reference.year+8)+1):
        try:candidate=date(year,month,day)
        except ValueError:continue
        if candidate>=reference.date():return candidate
    return None


def _clock_number(text):
    if text.isdecimal():return int(text)
    digits={'零':0,'〇':0,'一':1,'二':2,'两':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9}
    if text in digits:return digits[text]
    if text.count('十')==1:
        left,right=text.split('十')
        if (not left or left in digits) and (not right or right in digits):
            return (digits[left] if left else 1)*10+(digits[right] if right else 0)
    return None


def clock_parts(text):
    """Hour/minute/second plus date carry for '晚上十二点'."""
    match=CLOCK_RE.fullmatch(str(text).strip())
    if not match:return None
    h=_clock_number(match['hour']);mi=_clock_number(match['minute']) if match['minute'] else 0
    if match['fraction']:mi={'半':30,'一刻':15,'三刻':45}[match['fraction']]
    if h is None or mi is None or not 0<=h<=23 or not 0<=mi<=59:return None
    period=match['period'];carry=0
    if period in ('凌晨','早上','上午'):
        if h>12:return None
        if period=='凌晨' and h==12:h=0
    elif period in ('中午','下午','傍晚','晚上'):
        if period=='晚上' and h==12:h=0;carry=1
        elif h<12:h+=12
    return h,mi,0,carry


def _parse_clock(text: str) -> tuple[int, int, int] | None:
    parsed=clock_parts(text)
    return parsed[:3] if parsed else None


def _aware(dt: datetime | None) -> datetime | None:
    """把时间统一成"带时区"，避免 naive 与 aware 相减报 TypeError。

    踩过的坑：now() 返回带时区的时间（+08:00），而数据库里早先写入的
    时间戳可能不带时区，`now() - dt` 会直接抛
    "can't subtract offset-naive and offset-aware datetimes"。
    只要存在一条历史数据就会崩，所以在所有时间相减前统一。
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.astimezone()
    return dt


def humanize(dt: datetime | None) -> str:
    """相对时间描述，用于注入提示词。"""
    if not dt:
        return "未知"
    seconds = (now() - _aware(dt)).total_seconds()
    future = seconds < 0
    seconds = abs(seconds)
    if seconds < 60:
        return "片刻后" if future else "刚刚"
    if seconds < 3600:
        minutes = int(seconds // 60)
        return f"{minutes}分钟后" if future else f"{minutes}分钟前"
    if seconds < 86400:
        hours = int(seconds // 3600)
        return f"{hours}小时后" if future else f"{hours}小时前"
    days = int(seconds // 86400)
    return f"{days}天后" if future else f"{days}天前"


def as_local_text(dt: datetime | None) -> str:
    if not dt:
        return ""
    return dt.astimezone().strftime("%Y-%m-%d %H:%M")


__all__ = [
    "now",
    "iso",
    "parse_iso",
    "parse_flexible",
    "humanize",
    "as_local_text",
]
