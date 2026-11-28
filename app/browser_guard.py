"""Persistent CDP guardian, started BEFORE navigation; failure closes this browser."""
from __future__ import annotations
import ctypes,json,os,socket,sys,time,urllib.request
from pathlib import Path
from . import web_safety as policy

PAGE_SCRIPT=r"""(() => {
  window.open=()=>null;
  document.addEventListener('submit',e=>{e.preventDefault();e.stopImmediatePropagation();},true);
  document.addEventListener('click',e=>{const a=e.target.closest?.('a');if(a?.hasAttribute('download')){e.preventDefault();e.stopImmediatePropagation();}},true);
  document.addEventListener('change',e=>{if(e.target?.type==='file'){e.target.value='';e.stopImmediatePropagation();}},true);
  if(navigator.serviceWorker) navigator.serviceWorker.register=()=>Promise.reject(new Error('Public reading only'));
  for(const key of ['RTCPeerConnection','webkitRTCPeerConnection','WebSocket','WebTransport']) {
    try{Object.defineProperty(window,key,{value:function(){throw new Error('Public reading only')},configurable:false});}catch{}
  }
  if(navigator.sendBeacon)navigator.sendBeacon=()=>false;
  if(navigator.clipboard)for(const key of ['read','readText','write','writeText'])try{navigator.clipboard[key]=()=>Promise.reject(new Error('No clipboard access'));}catch{}
  if(navigator.mediaDevices)navigator.mediaDevices.getUserMedia=()=>Promise.reject(new Error('No device access'));
  for(const key of ['showOpenFilePicker','showSaveFilePicker','showDirectoryPicker'])try{window[key]=()=>Promise.reject(new Error('No file access'));}catch{}
})()"""

def alive(pid):
    if os.name!='nt':
        try:os.kill(pid,0);return True
        except OSError:return False
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.restype=ctypes.c_void_p
    handle=kernel.OpenProcess(0x1000,False,pid)
    if not handle:return False
    code=ctypes.c_ulong()
    try:return bool(kernel.GetExitCodeProcess(ctypes.c_void_p(handle),ctypes.byref(code))) and code.value==259
    finally:kernel.CloseHandle(ctypes.c_void_p(handle))

def endpoint(port,path):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(f'http://127.0.0.1:{port}'+path,timeout=2) as response:return json.load(response)

class Guard:
    def __init__(self,ws,page,via_proxy=False):self.ws=ws;self.page=page;self.via_proxy=via_proxy;self.counter=0;self.pending={};self.blocked=0;self.downloads_blocked=0
    def send(self,method,params=None,session=None,required=False):
        self.counter+=1;packet={'id':self.counter,'method':method,'params':params or {}}
        if session:packet['sessionId']=session
        self.ws.send(json.dumps(packet))
        if required:self.pending[self.counter]=(method,params or {},session)
        return self.counter
    def configure(self,session=None):
        for method,params in (
          ('Network.enable',{}),('Network.setCacheDisabled',{'cacheDisabled':True}),
          ('Network.setBypassServiceWorker',{'bypass':True}),('Page.enable',{}),
          ('Page.setInterceptFileChooserDialog',{'enabled':True}),
          ('Page.addScriptToEvaluateOnNewDocument',{'source':PAGE_SCRIPT}),
          ('Fetch.enable',{'patterns':[{'urlPattern':'*','requestStage':'Request'},{'urlPattern':'*','requestStage':'Response'}],'handleAuthRequests':True}),
          ('Target.setAutoAttach',{'autoAttach':True,'waitForDebuggerOnStart':True,'flatten':True})):
            self.send(method,params,session,True)
    def handle(self,event):
        if 'id' in event:
            command=self.pending.pop(event['id'],None)
            if command and 'error' in event:
                method,params,session=command
                if method in ('Fetch.continueResponse','Fetch.continueRequest') and event['error'].get('code')!=-32601:
                    # Navigation may cancel a paused request before our reply.
                    # Discard it; never continue with unfiltered response headers.
                    self.send('Fetch.failRequest',{'requestId':params['requestId'],'errorReason':'Aborted'},session)
                    return
                raise RuntimeError('Browser protection could not be installed: '+method)
            return
        method=event.get('method');p=event.get('params',{});session=event.get('sessionId')
        if method=='Fetch.requestPaused':
            if p.get('responseErrorReason'):
                self.send('Fetch.failRequest',{'requestId':p['requestId'],'errorReason':'Aborted'},session);return
            response='responseStatusCode' in p or 'responseErrorReason' in p
            safe=policy.response_allowed(p.get('responseHeaders',[])) if response else policy.request_allowed(p.get('request',{}),p.get('resourceType',''))
            if not safe:
                self.blocked+=1;self.send('Fetch.failRequest',{'requestId':p['requestId'],'errorReason':'BlockedByClient'},session)
            elif response:
                # Do not persist web account/session cookies in a companion window.
                headers=[h for h in p.get('responseHeaders',[]) if h.get('name','').lower() not in ('set-cookie','set-cookie2')]
                self.send('Fetch.continueResponse',{'requestId':p['requestId'],'responseCode':p['responseStatusCode'],'responseHeaders':headers},session,True)
            else:
                headers=[{'name':k,'value':str(v)} for k,v in p.get('request',{}).get('headers',{}).items() if k.lower() not in ('cookie','authorization','proxy-authorization')]
                self.send('Fetch.continueRequest',{'requestId':p['requestId'],'headers':headers},session,True)
        elif method=='Fetch.authRequired':self.send('Fetch.continueWithAuth',{'requestId':p['requestId'],'authChallengeResponse':{'response':'CancelAuth'}},session)
        elif method=='Network.responseReceived':
            response=p.get('response',{})
            if not self.via_proxy and not policy.response_allowed([],response.get('remoteIPAddress')):
                self.blocked+=1;self.send('Page.stopLoading',session=session);self.send('Page.navigate',{'url':'about:blank'},session)
        elif method=='Page.javascriptDialogOpening':self.send('Page.handleJavaScriptDialog',{'accept':False},session)
        elif method=='Page.fileChooserOpened':self.blocked+=1
        elif method=='Browser.downloadWillBegin':
            self.blocked+=1;self.downloads_blocked+=1
            self.send('Browser.cancelDownload',{'guid':p['guid']})
        elif method=='Target.attachedToTarget':
            info=p.get('targetInfo',{});child=p['sessionId']
            if info.get('type')=='iframe':
                self.configure(child);self.send('Runtime.runIfWaitingForDebugger',session=child)
            else:
                self.blocked+=1;self.send('Target.closeTarget',{'targetId':info['targetId']})

def run(port,page,owner,state_path,proxy_port):
    import websocket
    from . import safe_media_network
    ws=None;guard=None
    try:
        target=next(x for x in endpoint(port,'/json/list') if x['id']==page)
        ws=websocket.create_connection(target['webSocketDebuggerUrl'],timeout=.5,suppress_origin=True,http_proxy_host=None)
        with safe_media_network.proxy(roots=policy.RESOURCES,port=proxy_port,authenticated=False,max_connections=32):
            guard=Guard(ws,page,via_proxy=True)
            guard.send('Browser.setDownloadBehavior',{'behavior':'deny','eventsEnabled':True},required=True)
            for permission in ('microphone','camera','geolocation','notifications','clipboard-read','clipboard-write','midi','background-sync'):
                guard.send('Browser.setPermission',{'permission':{'name':permission},'setting':'denied'},required=True)
            guard.configure();deadline=time.monotonic()+12;last=0;ready=False
            while alive(owner):
                try:guard.handle(json.loads(ws.recv()))
                except websocket.WebSocketTimeoutException:pass
                if not ready:
                    if not guard.pending:ready=True
                    elif time.monotonic()>deadline:raise RuntimeError('Browser protection initialization timed out')
                if ready and time.monotonic()-last>.8:
                    temporary=state_path.with_suffix('.tmp')
                    temporary.write_text(json.dumps({'pid':os.getpid(),'owner':owner,'port':port,'page':page,'proxy_port':proxy_port,'ready':True,'heartbeat':time.time(),'blocked':guard.blocked,'downloads_blocked':guard.downloads_blocked}),encoding='utf-8')
                    temporary.replace(state_path);last=time.monotonic()
    except Exception as exc:
        try:state_path.write_text(json.dumps({'ready':False,'error':'网页保护已停止，专用窗口已关闭','diagnostic':str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__,'heartbeat':time.time()}),encoding='utf-8')
        except OSError:pass
    finally:
        # Fail closed, including when the owning service exits. Never close user profiles.
        try:
            browser=endpoint(port,'/json/version')
            with websocket.create_connection(browser['webSocketDebuggerUrl'],timeout=2,suppress_origin=True,http_proxy_host=None) as closer:
                closer.send(json.dumps({'id':1,'method':'Browser.close'}))
        except Exception:pass
        if ws:
            try:ws.close()
            except Exception:pass

if __name__=='__main__':
    root=Path(__file__).resolve().parent.parent
    sys.path.insert(0,str(root/'tools/computer-runtime'))
    run(int(sys.argv[1]),sys.argv[2],int(sys.argv[3]),Path(sys.argv[4]),int(sys.argv[5]))
