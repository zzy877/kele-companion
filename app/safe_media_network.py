"""Short-lived HTTPS gateway for approved media jobs; DNS is checked and pinned."""
from __future__ import annotations
import base64,hmac,ipaddress,select,socket,threading,time,uuid
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from .web_safety import domain_matches,parse_public

MEDIA_HOSTS={'bilibili.com','biliapi.net','biliapi.com','bilivideo.com','bilivideo.cn','hdslb.com',
 'youtube.com','youtubei.googleapis.com','googlevideo.com','ytimg.com','douyin.com','amemv.com',
 'douyincdn.com','douyinvod.com','douyinpic.com','byteimg.com','snssdk.com'}

def destination(authority,roots=MEDIA_HOSTS):
    parsed=parse_public('https://'+authority+'/')
    if not parsed or not domain_matches(parsed.hostname,roots):raise ValueError('地址超出公开内容范围')
    addresses={row[4][0] for row in socket.getaddrinfo(parsed.hostname,443,type=socket.SOCK_STREAM)}
    if not addresses or not all(ipaddress.ip_address(a).is_global for a in addresses):raise ValueError('下载目标不是安全的公网地址')
    return sorted(addresses,key=lambda a:(':' in a,a))[0],443

@contextmanager
def proxy(*,roots=MEDIA_HOSTS,port=0,authenticated=True,max_connections=4):
    secret=uuid.uuid4().hex;expected='Basic '+base64.b64encode(('kele:'+secret).encode()).decode()
    stop=threading.Event();slots=threading.BoundedSemaphore(max_connections)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_CONNECT(self):
            if authenticated and not hmac.compare_digest(self.headers.get('Proxy-Authorization',''),expected):self.send_error(407);return
            if not slots.acquire(False):self.send_error(429);return
            remote=None
            try:
                address=destination(self.path,roots)
                # Numeric address: a second DNS resolution cannot switch to a private IP.
                remote=socket.create_connection(address,timeout=8);self.connection.settimeout(5);remote.settimeout(5)
                self.send_response(200,'Connection established');self.end_headers()
                deadline=time.monotonic()+25
                while not stop.is_set() and time.monotonic()<deadline:
                    readable,_,_=select.select([self.connection,remote],[],[],.3)
                    for source in readable:
                        chunk=source.recv(65536)
                        if not chunk:return
                        (remote if source is self.connection else self.connection).sendall(chunk);deadline=time.monotonic()+25
            except (OSError,ValueError):
                if remote is None:
                    try:self.send_error(403,'Media destination blocked')
                    except OSError:pass
            finally:
                if remote:remote.close()
                slots.release();self.close_connection=True
        def do_GET(self):self.send_error(403,'Only approved HTTPS media connections')
        do_POST=do_GET;do_HEAD=do_GET;do_PUT=do_GET
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler);server.daemon_threads=True
    thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.1},daemon=True);thread.start()
    try:yield ('http://kele:'+secret+'@' if authenticated else 'http://')+f'127.0.0.1:{server.server_port}'
    finally:stop.set();server.shutdown();server.server_close();thread.join(timeout=2)
