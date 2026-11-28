"""Native Windows shell, profile-specific lifecycle and safe packaged workers."""
from __future__ import annotations
import base64,ctypes,hashlib,json,logging,os,socket,subprocess,sys,threading,time,urllib.error,urllib.parse,urllib.request,uuid
from logging.handlers import RotatingFileHandler
from pathlib import Path
from .runtime_paths import PATHS,ensure_profile
from .config import CONFIG
from .process_runtime import server_command,desktop_command

VERSION='0.2.0'
SPACE=PATHS.data/'windows-app'
NO_WINDOW=getattr(subprocess,'CREATE_NO_WINDOW',0)
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))

def atomic_json(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    with temporary.open('x',encoding='utf-8') as handle:json.dump(value,handle,ensure_ascii=False)
    os.replace(temporary,path)

def read_json(path,default):
    try:
        value=json.loads(path.read_text(encoding='utf-8'))
        return value if isinstance(value,dict) else default
    except (OSError,ValueError):return default

def same_origin(url,base):
    try:
        value=urllib.parse.urlsplit(url);target=urllib.parse.urlsplit(base)
        return value.scheme==target.scheme and value.hostname==target.hostname and value.port==target.port and not(value.username or value.password)
    except (ValueError,TypeError):return False

class ProfileLock:
    def __init__(self):self.handle=None
    def acquire(self):
        import msvcrt
        SPACE.mkdir(parents=True,exist_ok=True)
        self.handle=(SPACE/'instance.lock').open('a+b')
        if not self.handle.tell():self.handle.write(b'0');self.handle.flush()
        self.handle.seek(0)
        try:msvcrt.locking(self.handle.fileno(),msvcrt.LK_NBLCK,1);return True
        except OSError:self.handle.close();self.handle=None;return False
    def close(self):
        if self.handle:
            import msvcrt
            self.handle.seek(0);msvcrt.locking(self.handle.fileno(),msvcrt.LK_UNLCK,1)
            self.handle.close();self.handle=None

class ServerProcess:
    def __init__(self,port=None):
        self.port=port or int(CONFIG.get('server','port',PATHS.port))
        if not 1024<=self.port<=65535:raise ValueError('服务端口须在 1024–65535 之间')
        self.base=f'http://127.0.0.1:{self.port}'
        self.child=None;self.output=None
    def health(self):
        try:
            with HTTP.open(self.base+'/api/health',timeout=1) as response:health=json.load(response)
        except (OSError,ValueError):return False
        if not isinstance(health,dict) or health.get('profile',{}).get('instance_id')!=PATHS.instance_id:
            raise ValueError('这个端口正在被其他应用或档案使用，请关闭冲突应用或用 --port 另选端口')
        return health.get('ok') is True
    def start(self):
        if self.health():return
        try:
            with socket.create_connection(('127.0.0.1',self.port),timeout=.5):pass
        except OSError:pass
        else:raise ValueError('服务端口被其他程序占用，请用 --port 另选端口')
        SPACE.mkdir(parents=True,exist_ok=True)
        self.output=(SPACE/'service.log').open('ab',buffering=0)
        arguments=['--profile',PATHS.profile_id,'--data-home',str(PATHS.directory.parent.parent),
                   '--host','127.0.0.1','--port',str(self.port)]
        self.child=subprocess.Popen(server_command(*arguments),cwd=Path(__file__).resolve().parent.parent,
                    stdout=self.output,stderr=self.output,creationflags=NO_WINDOW)
        deadline=time.monotonic()+45
        while time.monotonic()<deadline and self.child.poll() is None:
            if self.health():return
            time.sleep(.2)
        self.close();raise RuntimeError('后台服务未能启动。可在本档案 windows-app/service.log 查看原因')
    def close(self):
        # Attached services belong to another owner. Never stop them here.
        if self.child and self.child.poll() is None:
            try:
                if self.health():
                    request=urllib.request.Request(self.base+'/api/shutdown',data=b'{}',headers={'Content-Type':'application/json'})
                    with HTTP.open(request,timeout=4) as response:response.read()
                self.child.wait(timeout=8)
            except (OSError,ValueError,subprocess.TimeoutExpired):
                if self.child.poll() is None:self.child.terminate();self.child.wait(timeout=5)
        if self.output:self.output.close();self.output=None

def autostart_path():
    # Delegate only location discovery, never the desktop pet's separate shortcut.
    from desktop_companion import startup_path
    return startup_path().with_name('Kele-App-'+PATHS.instance_id+'.lnk')

def set_autostart(enabled):
    target=autostart_path()
    if not enabled:
        if target.is_file():target.unlink()
        return
    from .process_runtime import frozen
    arguments=['--profile',PATHS.profile_id,'--data-home',str(PATHS.directory.parent.parent),'--startup']
    if not frozen():arguments.insert(0,str(Path(__file__).resolve().parent.parent/'kele_app.py'))
    def quote(value):return "'"+str(value).replace("'","''")+"'"
    command=("$s=New-Object -ComObject WScript.Shell; $l=$s.CreateShortcut("+quote(target)+
             "); $l.TargetPath="+quote(sys.executable)+"; $l.Arguments="+quote(subprocess.list2cmdline(arguments))+
             "; $l.WorkingDirectory="+quote(Path(sys.executable).parent)+"; $l.WindowStyle=7; $l.Save()")
    encoded=base64.b64encode(command.encode('utf-16-le')).decode()
    subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-EncodedCommand',encoded],
                   check=True,capture_output=True,timeout=15,creationflags=NO_WINDOW)

def smoke(server,args):
    def request(path,data=None):
        body=None if data is None else json.dumps(data).encode()
        req=urllib.request.Request(server.base+path,data=body,headers={'Content-Type':'application/json'})
        with HTTP.open(req,timeout=15) as response:return json.load(response)
    result={'version':VERSION,'frozen':bool(getattr(sys,'frozen',False)),'profile':PATHS.profile_id,
            'health':server.health(),'database_outside_install':not PATHS.directory.is_relative_to(Path(__file__).resolve().parent.parent)}
    personal=request('/api/personalization')
    result['first_run']=personal['setup_required']
    if not args.smoke_reuse:
        personal=request('/api/personalization/setup',{'name':'测试伙伴','call_name':'测试者','traits':['耐心','直接'],'relationship':'friend'})
        result['setup_saved']=personal['persona']['name']=='测试伙伴' and not personal['setup_required']
    else:result['setup_survives_restart']=personal['persona']['name']=='测试伙伴' and not personal['setup_required']
    calculated=request('/api/math/solve',{'operation':'limit','expression':'sin(x)/x','target':'0'})
    result['packaged_math_worker']=calculated['result']['exact']=='1'
    document=request('/api/files/read',{'name':'example.txt','data':base64.b64encode('只读文件测试'.encode()).decode()})
    result['packaged_file_worker']=document['file']['readonly'] and document['file']['text']=='只读文件测试'
    if not args.smoke_reuse:
        reply=request('/api/chat',{'text':'你好，这是安装包测试。'})
        result['offline_chat']=bool(reply.get('text'))
        request('/api/memories',{'type':'preference','content':'测试者喜欢安装包测试'})
    memories=request('/api/memories')['memories']
    result['memory_survives_restart' if args.smoke_reuse else 'memory_saved']=any(item['content']=='测试者喜欢安装包测试' for item in memories)
    for key in ('api_key','password'):assert key not in result
    return result

def native_policy(window,base):
    """Install handlers before the initial local document is loaded."""
    from System import Action
    from System.Windows.Forms import MessageBox,MessageBoxButtons,MessageBoxIcon,DialogResult
    from Microsoft.Web.WebView2.Core import CoreWebView2PermissionState
    def attach():
        core=window.native.browser.webview.CoreWebView2
        def navigate(sender,event):
            if not same_origin(str(event.Uri),base):event.Cancel=True
        def permission(sender,event):
            event.State=CoreWebView2PermissionState.Deny
            kind=str(event.PermissionKind)
            if not same_origin(str(event.Uri),base) or kind not in ('Microphone','Camera'):return
            label='麦克风' if kind=='Microphone' else '摄像头'
            answer=MessageBox.Show('允许当前可乐档案使用'+label+'吗？\n仅在你启用相关功能时使用，可在应用中随时关闭。',
                                   '可乐 · 设备授权',MessageBoxButtons.YesNo,MessageBoxIcon.Question)
            if answer==DialogResult.Yes:event.State=CoreWebView2PermissionState.Allow
        def new_window(sender,event):
            event.Handled=True
        # Replace pywebview's automatic external-opening handler. Remote pages never run in this window.
        core.NewWindowRequested-=window.native.browser.on_new_window_request
        core.NewWindowRequested+=new_window
        core.NavigationStarting+=navigate
        core.PermissionRequested+=permission
        window._kele_native_handlers=(navigate,permission,new_window)
    window.native.Invoke(Action(attach))

def run_app(args):
    if os.name!='nt':raise RuntimeError('此安装包面向 Windows 10/11')
    if args.smoke_report and (not args.data_home or not PATHS.profile_id.startswith('qa-')):
        raise ValueError('安装包自检只能使用显式指定的 qa- 临时档案')
    ensure_profile();SPACE.mkdir(parents=True,exist_ok=True)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('KeleCompanion.App')
    logger=logging.getLogger('kele-app');logger.setLevel(logging.INFO)
    handler=RotatingFileHandler(SPACE/'app.log',maxBytes=1024*1024,backupCount=2,encoding='utf-8')
    logger.addHandler(handler)
    lock=ProfileLock()
    if not lock.acquire():atomic_json(SPACE/'show.json',{'nonce':uuid.uuid4().hex});return 0
    # The installer uses this mutex to ask the app to exit before updating files.
    ctypes.windll.kernel32.CreateMutexW.restype=ctypes.c_void_p
    running_mutex=ctypes.windll.kernel32.CreateMutexW(None,False,'KeleCompanionAppRunning')
    server=ServerProcess(args.port);tray=None;resident=None;stop=threading.Event();exiting=threading.Event()
    report=None
    try:
        server.start()
        if args.smoke_report:
            report=smoke(server,args)
            if not args.smoke_ui:
                atomic_json(Path(args.smoke_report),report);return 0
        import webview
        from webview.menu import Menu,MenuAction,MenuSeparator
        webview.settings.update({'ALLOW_DOWNLOADS':False,'ALLOW_FILE_URLS':False,'IGNORE_SSL_ERRORS':False,
                                 'REMOTE_DEBUGGING_PORT':None,'OPEN_DEVTOOLS_IN_DEBUG':False,'OPEN_EXTERNAL_LINKS_IN_BROWSER':False})
        settings=read_json(SPACE/'preferences.json',{'close_to_tray':True})
        window=webview.create_window('可乐',server.base,width=1240,height=860,min_size=(440,620),background_color='#faf5ed')
        def show():window.show();window.restore()
        def exit_app():exiting.set();window.destroy()
        def closing():
            if not exiting.is_set() and tray is not None and settings.get('close_to_tray',True):
                window.hide();return False
        window.events.closing+=closing
        def close_mode():
            settings['close_to_tray']=not settings.get('close_to_tray',True)
            atomic_json(SPACE/'preferences.json',settings)
            from System.Windows.Forms import MessageBox
            MessageBox.Show('关闭窗口时'+('收起到托盘，仍在后台运行。' if settings['close_to_tray'] else '完全退出可乐。'),'可乐')
        def startup():
            set_autostart(not autostart_path().is_file())
            from System.Windows.Forms import MessageBox
            MessageBox.Show('开机启动'+('已开启。' if autostart_path().is_file() else '已关闭。'),'可乐')
        def pet():
            nonlocal resident
            if resident is not None and resident.poll() is None:
                from desktop_companion import signal_resident
                signal_resident('show');return
            resident=subprocess.Popen(desktop_command('--profile',PATHS.profile_id,'--data-home',str(PATHS.directory.parent.parent)),
                                      cwd=Path(__file__).resolve().parent.parent,creationflags=NO_WINDOW)
        def ready():
            nonlocal tray
            try:
                if not window.events.loaded.wait(35):raise RuntimeError('主窗口加载超时')
                if not getattr(window,'_kele_native_handlers',None):native_policy(window,server.base)
            except Exception:
                logger.error('Native window policy failed',exc_info=True)
                exiting.set();window.destroy();return
            if args.smoke_report:
                try:
                    deadline=time.monotonic()+35
                    while time.monotonic()<deadline:
                        probe=window.evaluate_js("JSON.stringify({ready:!!window.KelePersonalization?.current(),name:document.querySelector('#topName')?.textContent,webgl:!!window.KeleAvatarHost?.avatar?.loaded,media:!!navigator.mediaDevices?.getUserMedia})")
                        value=json.loads(probe)
                        if value.get('ready') and value.get('webgl'):break
                        time.sleep(.3)
                    report['native_window_loaded']=bool(value.get('ready'))
                    report['native_title_name']=value.get('name')
                    report['webview_media_api']=value.get('media')
                    report['native_webgl']=value.get('webgl')
                    report['no_node_bridge']=window.evaluate_js("typeof require==='undefined' && typeof process==='undefined'")
                    window.evaluate_js("location.href='https://example.invalid/';true")
                    time.sleep(.4)
                    report['native_navigation_confined']=same_origin(window.get_current_url(),server.base)
                    try:
                        from System import Func,Object
                        from System.IO import FileStream,FileMode
                        from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat
                        stream=FileStream(str(Path(args.smoke_report).with_suffix('.png')),FileMode.Create)
                        try:
                            task=window.native.Invoke(Func[Object](lambda:window.native.browser.webview.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,stream)))
                            task.Wait(10000)
                        finally:stream.Dispose()
                    except Exception:logger.warning('Test preview not captured',exc_info=True)
                    atomic_json(Path(args.smoke_report),report)
                finally:exit_app()
                return
            try:
                import pystray
                from PIL import Image
                icon=Image.open(Path(__file__).resolve().parent.parent/'web/avatar3d/portrait.png')
                tray=pystray.Icon('Kele-'+PATHS.instance_id,icon,'可乐 · 后台陪伴',
                    pystray.Menu(pystray.MenuItem('打开可乐',lambda *_:show(),default=True),
                                 pystray.MenuItem('桌面形象',lambda *_:pet()),
                                 pystray.MenuItem('退出可乐',lambda *_:exit_app())))
                threading.Thread(target=tray.run,daemon=True).start()
            except Exception:logger.warning('Tray unavailable; closing the window will exit')
            if args.startup and tray is not None:window.hide()
            last=''
            while not stop.wait(.5):
                command=read_json(SPACE/'show.json',{})
                if command.get('nonce') and command['nonce']!=last:last=command['nonce'];show()
        def refresh_title():
            # The service may have saved a new name after the shell loaded config.
            from .config import Config
            window.set_title(Config(PATHS.config).get('persona','name','可乐')+' · 可乐')
        window.events.loaded+=refresh_title
        menu=[Menu('可乐',[MenuAction('显示聊天',show),MenuAction('桌面形象',pet),MenuSeparator(),
                MenuAction('切换关闭窗口后的行为',close_mode),MenuAction('开启 / 关闭开机启动',startup),
                MenuSeparator(),MenuAction('退出可乐',exit_app)])]
        # Attach at before_load so a remote document never receives a bridge.
        window.events.before_load+=lambda:native_policy(window,server.base) if not getattr(window,'_kele_native_handlers',None) else None
        # ready runs on a worker thread after the GUI exists; it never receives JS arguments.
        webview.start(ready,gui='edgechromium',debug=False,private_mode=False,storage_path=str(SPACE/'webview2'),menu=menu,
                      icon=str(Path(__file__).resolve().parent.parent/'kele.ico') if getattr(sys,'frozen',False) else None)
        return 0
    finally:
        stop.set()
        if tray is not None:tray.stop()
        if resident is not None and resident.poll() is None:
            from desktop_companion import signal_resident
            signal_resident('stop')
            try:resident.wait(timeout=8)
            except subprocess.TimeoutExpired:resident.terminate()
        server.close();lock.close()
        if running_mutex:ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(running_mutex))
        handler.close();logger.removeHandler(handler)
