"""可乐专用 Edge 窗口：读取、官方站搜索、结果打开、播放控制。"""
from __future__ import annotations
from .process_runtime import worker_command
import base64,html,json,os,random,re,socket,subprocess,sys,threading,time,urllib.request
from pathlib import Path
from contextlib import contextmanager
from urllib.parse import quote,urlparse
from . import web_safety

ROOT=Path(__file__).resolve().parent.parent
from .runtime_paths import PATHS
sys.path.insert(0,str(ROOT/'tools/computer-runtime'))
_LOCK=threading.RLock();_PORT=None;_PAGE=None;_PROXY_PORT=None
SITES=web_safety.SITES
ALLOWED=web_safety.ROOTS
_GUARD=None

def guard_status():
    try:
        data=json.loads((PATHS.data/'computer-browser-safe-v2/guard.json').read_text(encoding='utf-8'))
        data['active']=bool(data.get('ready') and data.get('owner')==os.getpid() and time.time()-data.get('heartbeat',0)<8 and (_GUARD is None or _GUARD.poll() is None))
        return data
    except (OSError,ValueError):return {'active':False}

def _protect():
    global _GUARD
    state=guard_status()
    if state.get('active') and state.get('port')==_PORT and state.get('page')==_PAGE:return
    if _GUARD is not None and _GUARD.poll() is None:raise RuntimeError('网页保护暂时没有响应，本次不会进行新的网页操作')
    if state.get('ready') and state.get('owner')!=os.getpid():
        from .browser_guard import alive
        if alive(state.get('owner',0)):raise RuntimeError('另一个可乐进程正在保护网页窗口，请稍后重试')
    state_path=PATHS.data/'computer-browser-safe-v2/guard.json'
    if not _PROXY_PORT:raise RuntimeError('专用窗口缺少安全网络出口，本次不会打开网页')
    _GUARD=subprocess.Popen(worker_command('app.browser_guard',_PORT,_PAGE,os.getpid(),state_path,_PROXY_PORT),cwd=Path(__file__).resolve().parent.parent,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    deadline=time.monotonic()+14
    while time.monotonic()<deadline:
        if _GUARD.poll() is not None:break
        state=guard_status()
        if state.get('active') and state.get('port')==_PORT and state.get('page')==_PAGE:return
        time.sleep(.1)
    raise RuntimeError('网页保护未能启动，本次不会打开网页')

def allowed(url):
    return web_safety.allowed(url)

def _http(path,method='GET'):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(urllib.request.Request(f'http://127.0.0.1:{_PORT}'+path,method=method),timeout=3) as r:return json.load(r)

def ensure():
    global _PORT,_PAGE,_PROXY_PORT
    if _PORT:
        try:
            pages=_http('/json/list')
        except Exception:pages=[]
        if any(p['id']==_PAGE for p in pages):_protect();return
    edge=next((p for p in [Path(os.environ.get('PROGRAMFILES(X86)',r'C:\Program Files (x86)'))/'Microsoft/Edge/Application/msedge.exe',
                           Path(os.environ.get('PROGRAMFILES',r'C:\Program Files'))/'Microsoft/Edge/Application/msedge.exe'] if p.is_file()),None)
    if edge is None:raise RuntimeError('没有找到可乐网页窗口需要的 Edge')
    # 固定专用用户目录，与用户自己的浏览器登录/标签页隔离；端口不对外暴露。
    profile=PATHS.data/'computer-browser-safe-v2';profile.mkdir(parents=True,exist_ok=True)
    saved=profile/'endpoint.json'
    if saved.exists():
        try:
            endpoint=json.loads(saved.read_text());_PORT=int(endpoint['port']);_PAGE=endpoint['page'];_PROXY_PORT=int(endpoint['proxy_port'])
            pages=_http('/json/list')
        except Exception:pages=[]
        if any(p['id']==_PAGE for p in pages):_protect();return
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));_PROXY_PORT=sock.getsockname()[1]
    preferences=profile/'Default/Preferences';preferences.parent.mkdir(exist_ok=True)
    # This is an exclusively new public-reading profile; no user credentials imported.
    preferences.write_text(json.dumps({'credentials_enable_service':False,'profile':{'password_manager_enabled':False,
        'default_content_setting_values':{'automatic_downloads':2,'popups':2,'notifications':2,'geolocation':2,'media_stream_mic':2,'media_stream_camera':2,'clipboard':2}},
        'safebrowsing':{'enabled':True,'enhanced':False}}),encoding='utf-8')
    subprocess.Popen([str(edge),f'--user-data-dir={profile}',f'--remote-debugging-port={port}',
                      '--remote-debugging-address=127.0.0.1','--no-first-run','--no-default-browser-check',
                      '--disable-sync','--disable-extensions','--disable-background-networking','--disable-quic',
                      '--force-webrtc-ip-handling-policy=disable_non_proxied_udp',
                      f'--proxy-server=http://127.0.0.1:{_PROXY_PORT}','--proxy-bypass-list=<-loopback>',
                      '--autoplay-policy=no-user-gesture-required','--new-window','about:blank'],shell=False)
    _PORT=port;deadline=time.monotonic()+12
    while time.monotonic()<deadline:
        try:
            pages=[p for p in _http('/json/list') if p.get('type')=='page']
        except Exception:pages=[]
        if pages:
            _PAGE=pages[0]['id'];saved.write_text(json.dumps({'port':port,'page':_PAGE,'proxy_port':_PROXY_PORT}),encoding='utf-8');_protect();return
        time.sleep(.2)
    raise RuntimeError('专用网页窗口启动超时；请关闭旧的可乐网页窗口后重试')

class CDP:
    def __enter__(self):
        import websocket
        page=next((p for p in _http('/json/list') if p['id']==_PAGE),None)
        if not page:raise RuntimeError('可乐的网页标签已关闭')
        self.ws=websocket.create_connection(page['webSocketDebuggerUrl'],timeout=12,suppress_origin=True,http_proxy_host=None)
        self.id=0;return self
    def __exit__(self,*args):self.ws.close()
    def call(self,method,params=None):
        self.id+=1;self.ws.send(json.dumps({'id':self.id,'method':method,'params':params or {}}))
        while True:
            event=json.loads(self.ws.recv())
            if event.get('id')!=self.id:continue
            if 'error' in event:raise RuntimeError(event['error'].get('message','网页控制失败'))
            return event.get('result',{})
    def evaluate(self,source):
        result=self.call('Runtime.evaluate',{'expression':source,'returnByValue':True,'awaitPromise':True})
        if result.get('exceptionDetails'):raise RuntimeError('网页控件暂时不可用')
        return result.get('result',{}).get('value')

SNAPSHOT="""(() => {
 const visible=e=>!!(e.getClientRects().length)&&getComputedStyle(e).visibility!=='hidden';
 const links=[...document.querySelectorAll('a[href]')].filter(visible).map(a=>({title:(a.getAttribute('title')||a.querySelector('[title]')?.getAttribute('title')||a.innerText||a.querySelector('img')?.alt||'').trim().slice(0,160),url:a.href})).filter(a=>a.title&&a.url).slice(0,250);
 const video=document.querySelector('video');
 return {title:document.title,url:location.href,text:(document.body?.innerText||'').slice(0,9000),links,
         video:video?{paused:video.paused,current_time:video.currentTime,duration:Number.isFinite(video.duration)?video.duration:null,ready_state:video.readyState}:null};
})()"""

def _snapshot(c,image=False):
    current=c.evaluate('location.href')
    if not allowed(current or ''):raise ValueError('当前网页不属于授权娱乐平台；已停止读取')
    if any(x in current for x in ('passport.','/account','/member','/pay','/message','/upload')):raise ValueError('这个页面不属于娱乐内容')
    data=c.evaluate(SNAPSHOT)
    if not allowed(data.get('url','')):raise ValueError('当前网页不属于授权娱乐平台；已停止读取')
    # 排除账号主页、投稿、登录/支付等页面；不采集个人页面内容。
    if any(x in data['url'] for x in ('passport.','/account','/member','/pay','/message','/upload')):raise ValueError('这个页面不属于娱乐内容')
    data['source']='companion_browser'
    data['text']=web_safety.redact(data.get('text',''));data['title']=web_safety.redact(data.get('title',''))[:160]
    data['links']=[a for a in data.get('links',[]) if allowed(a['url'])]
    if image:
        data['image']=c.call('Page.captureScreenshot',{'format':'jpeg','quality':76,'captureBeyondViewport':False}).get('data','')
    return data

def read(image=True):
    with _LOCK:
        ensure()
        with CDP() as c:return _snapshot(c,image)

@contextmanager
def navigation_mute(c,muted):
    # 自动打开时在播放器创建/自动播放之前静音，不干扰手动播放。
    script_id=None
    if muted is True:
        script="""window.__keleAutoMute=true;
        { const play=HTMLMediaElement.prototype.play;
          HTMLMediaElement.prototype.play=function(...args){if(window.__keleAutoMute){this.muted=true;this.defaultMuted=true;}return play.apply(this,args);};
          const mute=()=>{if(window.__keleAutoMute)document.querySelectorAll('video,audio').forEach(v=>{v.muted=true;v.defaultMuted=true;});};
          window.__keleMuteObserver=new MutationObserver(mute);
          window.__keleMuteObserver.observe(document,{childList:true,subtree:true});mute(); }
        """
        script_id=c.call('Page.addScriptToEvaluateOnNewDocument',{'source':script})['identifier']
    try:yield
    finally:
        if script_id:
            c.call('Page.removeScriptToEvaluateOnNewDocument',{'identifier':script_id})
            c.evaluate('window.__keleAutoMute=false;window.__keleMuteObserver?.disconnect();true')

def navigate(url,muted=None):
    if not allowed(url):raise ValueError('这个链接未通过公开浏览安全检查；没有打开。可在需求清单说明想看的站点')
    with _LOCK:
        ensure()
        with CDP() as c,navigation_mute(c,muted):
            c.call('Page.enable');c.call('Page.bringToFront');c.call('Page.navigate',{'url':url})
            deadline=time.monotonic()+12;last=None
            while time.monotonic()<deadline:
                time.sleep(.25)
                try:
                    candidate=_snapshot(c)
                    if candidate['url']!=url and candidate['url']=='about:blank':continue
                    search_page=('search.bilibili.com' in url or '/results?' in url or '/search/' in url)
                    video_page=('/video/' in url or '/bangumi/play/' in url or '/watch?' in url)
                    expected=urlparse(url);actual=urlparse(candidate['url'])
                    if actual.hostname!=expected.hostname:continue
                    if search_page and (actual.path!=expected.path or actual.query!=expected.query):continue
                    if video_page and not ('/video/' in actual.path or '/bangumi/play/' in actual.path or '/watch' in actual.path):continue
                    last=candidate
                    if search_page and content_links(last):return last
                    if video_page and last.get('video'):return last
                    if not search_page and not video_page and len(last.get('text',''))>200:return last
                except ValueError:continue
            if last:return last
            raise RuntimeError('网页未能加载，可能需要联网或手动完成平台验证')

def search(site,query):
    query=web_safety.safe_query(query)
    if site=='哔哩哔哩':url='https://search.bilibili.com/all?keyword='+quote(query)
    elif site=='抖音网页版':url='https://www.douyin.com/search/'+quote(query)
    elif site=='YouTube':url='https://www.youtube.com/results?search_query='+quote(query)
    elif site=='维基百科':url='https://zh.wikipedia.org/w/index.php?search='+quote(query)
    elif site=='百度百科':url='https://baike.baidu.com/search/word?word='+quote(query)
    elif site=='央视网':url='https://search.cctv.com/search.php?qtext='+quote(query)+'&type=video'
    elif site=='NASA':url='https://www.nasa.gov/?s='+quote(query)
    elif site in SITES:return navigate(SITES[site])
    else:raise ValueError('这个平台尚未接入搜索')
    return navigate(url)

def content_links(observation):
    links=[];seen=set()
    for item in observation.get('links',[]):
        url=item.get('url','');title=html.unescape(re.sub(r'<[^>]*>','',item.get('title',''))).strip()
        title=re.sub(r'\s+',' ',title)
        if web_safety.UNSAFE_QUERY.search(title):continue
        if re.fullmatch(r'[\d\s:]+(?:会员)?',title):continue
        if not allowed(url) or len(title)<2 or title in ('大会员','会员','观看','播放','查看更多','进入','详情') or url in seen:continue
        if ('bilibili.com/video/' in url or 'bilibili.com/bangumi/play/' in url or
                'youtube.com/watch?' in url or 'douyin.com/video/' in url or
                not web_safety.domain_matches(urlparse(url).hostname,{'bilibili.com','youtube.com','douyin.com'})):
            if 'bilibili.com' in url:url=url.split('?')[0]
            if url in seen:continue
            links.append({'title':title,'url':url});seen.add(url)
    return links

def open_result(index=1,title='',muted=None):
    observation=read(False);links=content_links(observation)
    if title:
        matched=[x for x in links if title.casefold() in x['title'].casefold()]
        if len(matched)!=1:raise ValueError('没有找到唯一匹配的结果，请说第几个')
        item=matched[0]
    else:
        if index<1 or index>len(links):raise ValueError('当前没有这个序号的视频结果')
        item=links[index-1]
    return navigate(item['url'],muted=muted)

def control(action,muted=None):
    if action not in ('play','pause','scroll','next'):raise ValueError('不支持的娱乐操作')
    with _LOCK:
        ensure()
        with CDP() as c:
            before=_snapshot(c)
            if action in ('play','pause'):
                script="""(async()=>{const v=document.querySelector('video');if(!v)return {ok:false,reason:'页面没有视频播放器'};MUTE;ACTION;return {ok:true,paused:v.paused,current_time:v.currentTime};})()""".replace('ACTION','await v.play()' if action=='play' else 'v.pause()').replace('MUTE',('v.muted='+('true' if muted else 'false')) if muted is not None else '')
                state=c.evaluate(script)
                if not state or not state.get('ok'):raise ValueError((state or {}).get('reason','无法控制播放器'))
            elif action=='scroll':c.evaluate('window.scrollBy({top:Math.round(innerHeight*.8),behavior:"instant"});true')
            else:
                # 专用抖音浏览页的下一条，不调用键盘或误触其他应用。
                if 'douyin.com' not in before['url']:raise ValueError('下一条仅支持抖音网页，其他平台请打开结果')
                c.call('Input.dispatchKeyEvent',{'type':'keyDown','key':'ArrowDown','code':'ArrowDown','windowsVirtualKeyCode':40})
                c.call('Input.dispatchKeyEvent',{'type':'keyUp','key':'ArrowDown','code':'ArrowDown','windowsVirtualKeyCode':40})
            time.sleep(.25)
            return _snapshot(c,True)
