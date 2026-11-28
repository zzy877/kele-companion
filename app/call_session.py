"""Validate an ephemeral browser call frame; never write it to disk or memory DB."""
import base64
import binascii
import io
import threading
import time
from PIL import Image, UnidentifiedImageError

MAX_ENCODED = 1_600_000
_leases = {}
_lease_lock = threading.Lock()


def update_lease(session_id, active):
    if not isinstance(session_id, str) or not 8 <= len(session_id) <= 80 or not all(c.isalnum() or c == '-' for c in session_id):
        raise ValueError('通话标识无效')
    with _lease_lock:
        current = time.monotonic()
        for key in list(_leases):
            if _leases[key] <= current:
                _leases.pop(key, None)
        if active:
            if len(_leases) >= 32 and session_id not in _leases:
                raise ValueError('同时打开的通话窗口过多')
            _leases[session_id] = current + 90
        else:
            _leases.pop(session_id, None)
    return {'active': bool(active)}


def active_call():
    with _lease_lock:
        return any(expiry > time.monotonic() for expiry in _leases.values())


def decode_call_frame(value):
    if value is None or value == '':
        return None
    if not isinstance(value, str) or len(value) > MAX_ENCODED:
        raise ValueError('通话画面过大，请重新打开摄像头')
    if not value.startswith(('data:image/jpeg;base64,', 'data:image/png;base64,')):
        raise ValueError('通话画面格式不支持')
    try:
        raw = base64.b64decode(value.split(',', 1)[1], validate=True)
        with Image.open(io.BytesIO(raw)) as image:
            if image.format not in ('JPEG', 'PNG') or not (1 <= image.width <= 4096 and 1 <= image.height <= 4096) or image.width * image.height > 8_000_000:
                raise ValueError('通话画面尺寸不支持')
            image.load()
            normalized = image.convert('RGB')
            normalized.thumbnail((960, 960))
            out = io.BytesIO()
            normalized.save(out, format='JPEG', quality=80)
            return out.getvalue()
    except (binascii.Error, UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError('通话画面未完整收到，请重试') from exc


def call_context(has_frame):
    observation = ('本轮附有用户浏览器摄像头的一张即时画面；可以结合这张画面自然回应。'
                   if has_frame else '本轮没有摄像头画面；不要描述用户当前外貌或环境，也不要再调用本机摄像头。没有画面不代表看到黑屏或黑暗，不能说镜头里是黑的。')
    return ('当前是与用户的视频通话，继续原有性格、关系与记忆。' + observation +
            '画面仅代表这一时刻，没有连续视频或此前画面，不能声称看过整段动作。'
            '先直接回答本轮问题，回复自然简短，留出接话空间；不要每轮追问或重复外貌细节。不要报处理时间或念出这些提示。')
