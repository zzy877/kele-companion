"""Authenticated HTTPS phone gateway; desktop administration stays loopback only.

This service never opens app.db. Chat/history go through narrowly selected local
routes. Pairing is issued only by the existing local UI; bearer secrets never
appear in URLs, logs, JavaScript storage, or persisted session records.
"""
from __future__ import annotations

import hashlib
import base64
import copy
import hmac
import http.client
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import threading
import time
from collections import OrderedDict
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

COOKIE = '__Host-kele_phone'
SESSION_SECONDS = 30 * 86400
MAX_BODY = 20_000
MAX_HEADER_BYTES = 16_384
MAX_HEADER_COUNT = 48
_service = None
_lifecycle_lock = threading.RLock()


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def message_public(row):
    if not isinstance(row, dict) or row.get('role') not in ('user', 'assistant'):
        return None
    return {key: row.get(key) for key in ('id', 'role', 'content', 'created_at')}


class RequestBudget:
    """Bounded in-memory budgets; no request content or secrets recorded."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.buckets = OrderedDict()

    def allow(self, address, category='request', limit=180, period=60):
        now = self.clock()
        key = (address, category)
        with self.lock:
            tokens, stamp = self.buckets.pop(key, (float(limit), now))
            tokens = min(float(limit), tokens + max(0, now-stamp)*limit/period)
            allowed = tokens >= 1
            self.buckets[key] = (tokens-1 if allowed else tokens, now)
            while len(self.buckets) > 512:
                self.buckets.popitem(last=False)
            return allowed


def strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key')
        result[key] = value
    return result


def protect_state(raw, decrypt=False):
    """Windows DPAPI binds session storage to this logon and computer."""
    if os.name != 'nt':
        raise OSError('Windows user-bound encryption is unavailable')
    import ctypes
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]
    buffer = ctypes.create_string_buffer(raw)
    source = Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if decrypt:
        func = crypt.CryptUnprotectData
        func.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        success = func(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target))
    else:
        func = crypt.CryptProtectData
        func.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        success = func(ctypes.byref(source), 'Kele phone sessions', None, None, None, 1, ctypes.byref(target))
    if not success:
        raise OSError('User-bound phone session encryption failed')
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel.LocalFree(ctypes.cast(target.data, ctypes.c_void_p))


class State:
    def __init__(self, directory, clock=time.time):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / 'devices.json'
        self.clock = clock
        self.lock = threading.RLock()
        self.pending = None
        self.pair_attempts = []
        self.failures = OrderedDict()
        self.active = {}
        if self.path.exists():
            record = json.loads(self.path.read_text(encoding='utf-8'))
            if record.get('format') == 'kele-dpapi-v1':
                try:
                    self.data = json.loads(protect_state(base64.b64decode(record['ciphertext'], validate=True), decrypt=True))
                except (ValueError, KeyError, OSError) as exc:
                    raise OSError('Cannot unlock phone sessions for this Windows user') from exc
            else:
                self.data = record
                if os.name == 'nt':
                    self.save()
        else:
            self.data = {'secret': secrets.token_hex(32), 'devices': {}, 'receipts': {}}
            self.save()

    def save(self):
        temp = self.path.with_suffix('.tmp')
        raw = json.dumps(self.data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        if os.name == 'nt':
            record = {'format': 'kele-dpapi-v1', 'ciphertext': base64.b64encode(protect_state(raw)).decode('ascii')}
            raw = json.dumps(record, separators=(',', ':')).encode('ascii')
        temp.write_bytes(raw)
        temp.replace(self.path)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def issue(self):
        with self.lock:
            if self.data.get('security', {}).get('exclusive'):
                raise ValueError('已锁定授权设备。请在本机明确选择「临时授权新设备」。')
            code = ''.join(secrets.choice('23456789ABCDEFGHJKLMNPQRSTUVWXYZ') for _ in range(12))
            self.pending = (digest(code), self.clock() + 600, False)
            return {'code': '-'.join(code[i:i+4] for i in range(0, 12, 4)), 'expires_in': 600}

    def security_status(self):
        with self.lock:
            policy = self.data.get('security', {})
            return {'exclusive': bool(policy.get('exclusive')),
                    'authorized_devices': len(policy.get('authorized_ids', [])),
                    'enrollment_open': bool(self.pending and self.pending[1] > self.clock() and self.pending[2]),
                    'storage_encryption': 'windows_user_dpapi' if os.name == 'nt' else 'filesystem_only'}

    def lock_current(self):
        with self.lock:
            if self.data.get('security', {}).get('exclusive'):
                self.pending = None
                return self.security_status()
            ids = [row['id'] for row in self.data['devices'].values() if row['expires'] > self.clock()]
            if not ids:
                raise ValueError('需要先在本机配对自己的手机，再锁定授权设备。')
            previous = self.data.get('security')
            self.data['security'] = {'exclusive': True, 'authorized_ids': ids}
            try:
                self.save()
            except OSError:
                if previous is None:self.data.pop('security', None)
                else:self.data['security'] = previous
                raise
            self.pending = None
            return self.security_status()

    def authorize_one(self):
        with self.lock:
            if not self.data.get('security', {}).get('exclusive'):
                raise ValueError('请先启用已授权设备专用模式。')
            code = ''.join(secrets.choice('23456789ABCDEFGHJKLMNPQRSTUVWXYZ') for _ in range(12))
            self.pending = (digest(code), self.clock() + 120, True)
            return {'code': '-'.join(code[i:i+4] for i in range(0, 12, 4)), 'expires_in': 120}

    def pair(self, code, label, address):
        with self.lock:
            now = self.clock()
            policy = self.data.get('security', {})
            if policy.get('exclusive') and not (self.pending and self.pending[1] > now and self.pending[2]):
                raise ValueError('仅允许已授权设备；请在电脑临时授权新设备。')
            self.pair_attempts = [stamp for stamp in self.pair_attempts if now-stamp < 900]
            if len(self.pair_attempts) >= 64:
                raise PermissionError('配对尝试过多，请稍后再试。')
            attempts = [t for t in self.failures.get(address, []) if now-t < 900]
            self.failures[address] = attempts
            self.failures.move_to_end(address)
            while len(self.failures) > 256:
                self.failures.popitem(last=False)
            if len(attempts) >= 8:
                raise PermissionError('尝试过多，请 15 分钟后再配对。')
            normalized = re.sub(r'[-\s]', '', str(code)).upper()
            if (not self.pending or now >= self.pending[1]
                    or not hmac.compare_digest(self.pending[0], digest(normalized))):
                attempts.append(now)
                self.pair_attempts.append(now)
                raise ValueError('配对码无效或已过期，请在电脑端重新生成。')
            devices = {key: row for key, row in self.data['devices'].items() if row['expires'] > now}
            if len(devices) >= 8:
                raise ValueError('已配对 8 台设备，请先在电脑上移除旧设备。')
            previous = copy.deepcopy(self.data)
            self.data['devices'] = devices
            token = secrets.token_urlsafe(32)
            key = digest(token)
            devices[key] = {'id': secrets.token_hex(8), 'label': str(label or '我的手机')[:40],
                            'created': now, 'last_seen': now, 'expires': now + SESSION_SECONDS}
            if policy.get('exclusive'):
                policy['authorized_ids'].append(devices[key]['id'])
            try:
                self.save()
            except OSError:
                self.data = previous
                raise
            self.pending = None
            return token

    def session(self, token):
        with self.lock:
            key = digest(token)
            row = self.data['devices'].get(key)
            if not row or row['expires'] <= self.clock() or not self.authorized(row):
                return None
            if self.clock() - row['last_seen'] > 300:
                row['last_seen'] = self.clock()
                self.save()
            csrf = hmac.new(bytes.fromhex(self.data['secret']), key.encode(), hashlib.sha256).hexdigest()
            return key, dict(row), csrf

    def valid(self, key):
        with self.lock:
            row = self.data['devices'].get(key)
            return bool(row and row['expires'] > self.clock() and self.authorized(row))

    def authorized(self, row):
        policy = self.data.get('security', {})
        return not policy.get('exclusive') or row['id'] in policy.get('authorized_ids', [])

    def revoke(self, device_id):
        with self.lock:
            for key, row in list(self.data['devices'].items()):
                if row['id'] == device_id:
                    previous = copy.deepcopy(self.data)
                    del self.data['devices'][key]
                    policy = self.data.get('security', {})
                    policy['authorized_ids'] = [item for item in policy.get('authorized_ids', []) if item != device_id]
                    try:
                        self.save()
                    except OSError:
                        self.data = previous
                        raise
                    return self.active.get(key)
            return None

    def claim(self, key, client_id):
        with self.lock:
            if not self.valid(key):
                raise PermissionError('设备已移除，请重新配对。')
            now = self.clock()
            receipts = self.data['receipts']
            receipt_key = key + ':' + client_id
            if receipt_key in receipts and now-receipts[receipt_key] < 86400:
                raise ValueError('这条消息已经接收，请刷新聊天记录，不要重复发送。')
            if key in self.active:
                raise ValueError('上一条回复还没有结束，请稍等或停止回复。')
            if len(self.active) >= 4:
                raise ValueError('可乐正在回复，请稍后再发。')
            recent = [stamp for rid, stamp in receipts.items() if rid.startswith(key + ':') and now-stamp < 60]
            if len(recent) >= 12:
                raise ValueError('消息有点密，稍等一下再说。')
            request_id = 'phone-' + secrets.token_hex(24)
            self.active[key] = (client_id, request_id)
            receipts[receipt_key] = now
            kept = [(rid, stamp) for rid, stamp in receipts.items() if now-stamp < 86400]
            self.data['receipts'] = dict(kept[-3000:])
            try:
                self.save()
            except OSError:
                self.active.pop(key, None)
                self.data['receipts'].pop(receipt_key, None)
                raise
            return request_id

    def release(self, key, request_id):
        with self.lock:
            current = self.active.get(key)
            if current and current[1] == request_id:
                del self.active[key]

    def request_for(self, key, client_id):
        with self.lock:
            current = self.active.get(key)
            return current[1] if current and current[0] == client_id else None


class PhoneServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, service, context):
        self.service = service
        self.context = context
        self.slots = threading.BoundedSemaphore(24)
        self.peer_lock = threading.Lock()
        self.peers = {}
        super().__init__(address, handler)

    def get_request(self):
        connection, address = self.socket.accept()
        connection.settimeout(12)
        try:
            return self.context.wrap_socket(connection, server_side=True, do_handshake_on_connect=False), address
        except Exception:
            connection.close()
            raise

    def process_request(self, request, address):
        peer = address[0]
        with self.peer_lock:
            if self.peers.get(peer, 0) >= 8:
                self.shutdown_request(request)
                return
            self.peers[peer] = self.peers.get(peer, 0) + 1
        if not self.slots.acquire(blocking=False):
            self.release_peer(peer)
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except Exception:
            self.slots.release()
            self.release_peer(peer)
            raise

    def release_peer(self, peer):
        with self.peer_lock:
            remaining = self.peers.get(peer, 0) - 1
            if remaining > 0:
                self.peers[peer] = remaining
            else:
                self.peers.pop(peer, None)

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()
            self.release_peer(address[0])

    def handle_error(self, request, address):
        pass  # Never log request text, cookies, pairing codes, or upstream errors.


class Service:
    def __init__(self, backend_port, directory, web_dir, settings):
        self.backend_port = backend_port
        self.directory = Path(directory)
        self.web_dir = Path(web_dir)
        self.settings = settings
        self.closing = threading.Event()
        self.state = State(directory)
        self.budget = RequestBudget()
        self.port = int(settings.get('port', 8743))
        self.hosts = {f'{host}:{self.port}' for host in settings['addresses'] + ['127.0.0.1', 'localhost']}
        self.networks = [ipaddress.ip_network(value) for value in settings['networks']]
        self.networks.append(ipaddress.ip_network('127.0.0.0/8'))
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(str(self.directory/'phone.crt'), str(self.directory/'phone.key'))
        self.httpd = PhoneServer((settings.get('bind', '0.0.0.0'), self.port), PhoneHandler, self, context)

    def start(self):
        self.thread = threading.Thread(target=self.httpd.serve_forever, name='kele-phone', daemon=True)
        self.thread.start()

    def close(self):
        self.closing.set()
        with self.state.lock:
            requests = [item[1] for item in self.state.active.values()]
        for request_id in requests:
            self.cancel(request_id)
        self.httpd.shutdown()
        self.httpd.server_close()

    def connect(self):
        return http.client.HTTPConnection('127.0.0.1', self.backend_port, timeout=90)

    def local_json(self, method, path, payload=None, timeout=5):
        connection = http.client.HTTPConnection('127.0.0.1', self.backend_port, timeout=timeout)
        try:
            body = json.dumps(payload).encode() if payload is not None else None
            connection.request(method, path, body, {'Content-Type': 'application/json'})
            response = connection.getresponse()
            raw = response.read(2_000_001)
            if response.status != 200 or len(raw) > 2_000_000:
                raise OSError('Backend unavailable')
            return json.loads(raw)
        finally:
            connection.close()

    def cancel(self, request_id):
        try:
            return self.local_json('POST', '/api/chat/stop', {'request_id': request_id}, timeout=2)
        except (OSError, ValueError, http.client.HTTPException):
            return {'stopping': False}

    def status(self):
        with self.state.lock:
            devices = [dict(row) for row in self.state.data['devices'].values() if row['expires'] > time.time()]
        public = self.directory.parent.parent/'手机连接'
        firewall = 'unknown'
        try:
            firewall = json.loads((public/'连接状态.json').read_text(encoding='utf-8-sig')).get('firewall', 'unknown')
        except (OSError, ValueError):
            pass
        return {'enabled': True, 'port': self.port, 'urls': [f'https://{host}:{self.port}/' for host in self.settings['addresses']],
                'devices': devices, 'fingerprint': self.settings.get('fingerprint', ''), 'same_network': True,
                'firewall': firewall, 'setup_folder': str(public), 'security': self.state.security_status()}


class PhoneHandler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'KelePhone'
    sys_version = ''

    def log_message(self, *args):
        pass

    def parse_request(self):
        if not super().parse_request():
            return False
        headers = list(self.headers.raw_items())
        if len(headers) > MAX_HEADER_COUNT or sum(len(k)+len(v)+4 for k, v in headers) > MAX_HEADER_BYTES:
            self.error(431, '请求头过大。')
            return False
        for name in ('Host', 'Origin', 'Content-Length', 'Content-Type', 'Cookie', 'X-Kele-CSRF', 'Sec-Fetch-Site'):
            if len(self.headers.get_all(name, [])) > 1:
                self.error(400, '请求格式不正确。')
                return False
        if (self.headers.get('Transfer-Encoding') or self.headers.get('Expect')
                or len(self.path) > 1024 or not self.path.startswith('/')
                or self.path.startswith('//') or '#' in self.path or '\\' in self.path):
            self.error(400, '请求格式不正确。')
            return False
        if self.command in ('GET', 'HEAD') and self.headers.get('Content-Length', '0') != '0':
            self.error(400, '请求格式不正确。')
            return False
        if not self.service.budget.allow(self.client_address[0]):
            self.error(429, '访问有点频繁，请稍后重试。')
            return False
        return True

    def handle_expect_100(self):
        self.error(417, '此入口不接受分段预发送。')
        return False

    def send_error(self, code, message=None, explain=None):
        self.error(code, '请求无法处理。')

    @property
    def service(self):
        return self.server.service

    def guard(self, mutation=False):
        host = self.headers.get('Host', '').lower()
        peer = ipaddress.ip_address(self.client_address[0])
        if host not in self.service.hosts or not any(peer in net for net in self.service.networks):
            return False
        origin = self.headers.get('Origin')
        if origin and origin != 'https://' + host:
            return False
        if mutation and origin != 'https://' + host:
            return False
        if self.headers.get('Sec-Fetch-Site') in ('cross-site', 'same-site'):
            return False
        return True

    def headers_secure(self):
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; worker-src 'self'; manifest-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        self.send_header('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
        self.send_header('X-DNS-Prefetch-Control', 'off')
        self.send_header('Connection', 'close')
        self.close_connection = True

    def send(self, status, data, kind='application/json; charset=utf-8', cookie=None):
        raw = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.headers_secure()
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(raw)))
        if status == 429:
            self.send_header('Retry-After', '15')
        if cookie:
            self.send_header('Set-Cookie', cookie)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(raw)

    def error(self, status, message):
        self.send(status, {'error': message})

    def authenticate(self, mutation=False):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get('Cookie', ''))
            token = cookies[COOKIE].value if COOKIE in cookies else ''
        except Exception:
            token = ''
        session = self.service.state.session(token) if re.fullmatch(r'[A-Za-z0-9_-]{43}', token) else None
        if not session:
            if not self.service.budget.allow(self.client_address[0], 'unauthenticated', limit=20, period=60):
                self.error(429, '连接验证有点频繁，请稍后再试。')
                return None
            self.error(401, '请先用电脑端生成的配对码连接。')
            return None
        supplied = self.headers.get('X-Kele-CSRF', '')
        if mutation and (not supplied.isascii() or not hmac.compare_digest(supplied, session[2])):
            self.error(403, '连接验证已更新，请刷新页面。')
            return None
        return session

    def read_payload(self):
        if (self.headers.get('Transfer-Encoding')
                or len(self.headers.get_all('Content-Length', [])) != 1):
            raise ValueError('请求格式不正确。')
        raw_length = self.headers.get('Content-Length', '')
        if not re.fullmatch(r'[0-9]{1,5}', raw_length):
            raise ValueError('请求格式不正确。')
        length = int(raw_length)
        if not 1 <= length <= MAX_BODY:
            raise ValueError('消息过长，请分成几段发。')
        raw = self.rfile.read(length)
        if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
            raise ValueError('请求格式不正确。')
        payload = json.loads(raw.decode('utf-8'), object_pairs_hook=strict_object,
                             parse_constant=lambda value: (_ for _ in ()).throw(ValueError('Invalid constant')))
        if not isinstance(payload, dict):
            raise ValueError('请求格式不正确。')
        return payload

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.guard():
            return self.error(403, '此连接不被允许。')
        parsed = urlsplit(self.path)
        if parsed.query:
            return self.error(404, '页面不存在。')
        static = {'/': ('index.html', 'text/html; charset=utf-8'),
                  '/mobile.js': ('mobile.js', 'application/javascript; charset=utf-8'),
                  '/mobile.css': ('mobile.css', 'text/css; charset=utf-8'),
                  '/sw.js': ('sw.js', 'application/javascript; charset=utf-8'),
                  '/offline.html': ('offline.html', 'text/html; charset=utf-8'),
                  '/offline.css': ('offline.css', 'text/css; charset=utf-8'),
                  '/manifest.webmanifest': ('manifest.webmanifest', 'application/manifest+json; charset=utf-8'),
                  '/icon-180.png': ('icon-180.png', 'image/png'),
                  '/icon-192.png': ('icon-192.png', 'image/png'),
                  '/icon-512.png': ('icon-512.png', 'image/png')}
        if parsed.path in static:
            filename, kind = static[parsed.path]
            return self.send(200, (self.service.web_dir/'mobile'/filename).read_bytes(), kind)
        if parsed.path == '/portrait.png':
            return self.send(200, (self.service.web_dir/'avatar3d/portrait.png').read_bytes(), 'image/png')
        if parsed.path not in ('/m/session', '/m/history'):
            return self.error(404, '页面不存在。')
        session = self.authenticate()
        if not session:
            return
        if parsed.path == '/m/session':
            return self.send(200, {'ok': True, 'csrf': session[2], 'label': session[1]['label']})
        try:
            result = self.service.local_json('GET', '/api/history?limit=120')
            messages = [message_public(row) for row in result.get('messages', [])]
            return self.send(200, {'messages': [row for row in messages if row], 'stage': result.get('stage', '')})
        except (OSError, ValueError, http.client.HTTPException):
            return self.error(503, '电脑上的可乐暂时没有连接，稍后会自动重连。')

    def do_POST(self):
        if not self.guard(mutation=True):
            return self.error(403, '此连接不被允许。')
        if self.path not in ('/m/pair', '/m/chat', '/m/stop', '/m/logout'):
            return self.error(404, '此入口只提供手机聊天。')
        session = None
        if self.path != '/m/pair':
            session = self.authenticate(mutation=True)
            if not session:
                return
        try:
            payload = self.read_payload()
            if self.path == '/m/pair':
                if set(payload) - {'code', 'label'} or not isinstance(payload.get('code'), str):
                    raise ValueError('请输入配对码。')
                if not isinstance(payload.get('label', ''), str) or len(payload.get('label', '')) > 40 or len(payload['code']) > 32:
                    raise ValueError('设备名称或配对码无效。')
                token = self.service.state.pair(payload['code'], payload.get('label'), self.client_address[0])
                return self.send(200, {'ok': True}, cookie=f'{COOKIE}={token}; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_SECONDS}')
            key, row, csrf = session
            if self.path == '/m/logout':
                if payload:
                    raise ValueError('退出请求无效。')
                active = self.service.state.revoke(row['id'])
                if active:
                    self.service.cancel(active[1])
                return self.send(200, {'ok': True}, cookie=f'{COOKIE}=; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age=0')
            client_id = payload.get('id')
            if not isinstance(client_id, str) or not re.fullmatch('[a-f0-9]{32}', client_id):
                raise ValueError('消息编号无效。')
            if self.path == '/m/stop':
                if set(payload) != {'id'}:
                    raise ValueError('停止请求无效。')
                request_id = self.service.state.request_for(key, client_id)
                result = self.service.cancel(request_id) if request_id else {'stopping': False}
                return self.send(200, {'stopping': bool(result.get('stopping'))})
            if set(payload) != {'text', 'id'} or not isinstance(payload['text'], str) or not 1 <= len(payload['text'].strip()) <= 4000:
                raise ValueError('请输入 1 至 4000 字的消息。')
            request_id = self.service.state.claim(key, client_id)
        except PermissionError as exc:
            return self.error(429, str(exc))
        except (ValueError, UnicodeError, TypeError, RecursionError):
            return self.error(400, '内容无效、配对码已过期，或该消息已接收；请检查后重试。')
        except TimeoutError:
            return self.error(408, '请求接收超时，请重新连接。')
        self.forward_chat(session[0], request_id, payload['text'].strip())

    def event(self, payload):
        raw = ('data: ' + json.dumps(payload, ensure_ascii=False) + '\n\n').encode('utf-8')
        self.wfile.write(f'{len(raw):X}\r\n'.encode() + raw + b'\r\n')
        self.wfile.flush()

    def forward_chat(self, key, request_id, text):
        connection = self.service.connect()
        started = False
        complete = False
        try:
            if not self.service.state.valid(key) or self.service.closing.is_set():
                return self.error(401, '设备已移除，请重新配对。')
            connection.request('POST', '/api/mobile/chat/stream', json.dumps({'text': text, 'request_id': request_id}).encode(), {'Content-Type': 'application/json'})
            response = connection.getresponse()
            if response.status != 200:
                return self.error(503, '可乐暂时没有接通。消息可能已收到，请刷新记录后再试。')
            self.send_response(200)
            self.headers_secure()
            self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()
            started = True
            total = 0
            while True:
                line = response.readline(131073)
                if not line:
                    break
                total += len(line)
                if len(line) > 131072 or total > 2_000_000 or not self.service.state.valid(key) or self.service.closing.is_set():
                    raise OSError('Stream closed')
                if not line.startswith(b'data:'):
                    continue
                value = json.loads(line[5:])
                if not isinstance(value, dict):
                    raise ValueError('Invalid upstream event')
                kind = value.get('type')
                if kind in ('delta', 'ack'):
                    self.event({'type': kind, 'text': str(value.get('text', ''))[:16000]})
                elif kind in ('user_saved', 'done'):
                    message = message_public(value.get('message'))
                    if message:
                        self.event({'type': kind, 'message': message, 'reply_status': value.get('reply_status')})
                    if kind == 'done':
                        complete = True
                elif kind == 'error':
                    self.event({'type': 'error', 'message': '回复遇到问题，请刷新聊天记录后再试。'})
            if not complete:
                self.event({'type': 'error', 'message': '连接中断了，请刷新查看已保存的聊天。'})
        except (OSError, ValueError, http.client.HTTPException):
            if started:
                try:
                    self.event({'type': 'error', 'message': '连接暂时中断，请刷新查看聊天记录。'})
                except OSError:
                    pass
            else:
                try:
                    self.error(503, '电脑上的可乐暂时没有连上，请稍后重连。')
                except OSError:
                    pass
        finally:
            if not complete:
                self.service.cancel(request_id)
            connection.close()
            self.service.state.release(key, request_id)
            if started:
                try:
                    self.wfile.write(b'0\r\n\r\n')
                    self.wfile.flush()
                except OSError:
                    pass

    def do_DELETE(self):
        self.error(405, '手机端不提供删除或管理接口。')

    do_PUT = do_DELETE
    do_PATCH = do_DELETE
    do_OPTIONS = do_DELETE


def start(backend_port, directory, web_dir):
    global _service
    with _lifecycle_lock:
        if _service:
            return _service
        directory = Path(directory)/'mobile-link'
        path = directory/'settings.json'
        if not path.exists():
            return None
        settings = json.loads(path.read_text(encoding='utf-8'))
        if not settings.get('enabled'):
            return None
        service = Service(backend_port, directory, web_dir, settings)
        service.start()
        _service = service
        return service


def status():
    return _service.status() if _service else {'enabled': False, 'urls': [], 'devices': []}


def issue_pairing():
    if not _service:
        raise ValueError('手机入口尚未启动，请先完成手机连接配置。')
    return _service.state.issue()


def lock_devices():
    if not _service:
        raise ValueError('手机入口未启动。')
    return _service.state.lock_current()


def authorize_one_device():
    if not _service:
        raise ValueError('手机入口未启动。')
    return _service.state.authorize_one()


def revoke(device_id):
    if _service:
        active = _service.state.revoke(device_id)
        if active:
            _service.cancel(active[1])
    return {'ok': True}


def stop():
    global _service
    with _lifecycle_lock:
        if _service:
            _service.close()
            _service = None


def reload(backend_port, directory, web_dir):
    with _lifecycle_lock:
        stop()
        start(backend_port, directory, web_dir)
        return status()
