"""独立子进程读取指定窗口，截图仅在内存，不采集整张桌面。"""
from __future__ import annotations
import base64,ctypes,io,json,sys,re
from ctypes import wintypes as w
from pathlib import Path

SENSITIVE=re.compile(r'密码|口令|验证码|支付|转账|银行卡|password|sign.?in|log.?in|payment|checkout|登录|登陆|微信|WeChat|QQ$|WhatsApp|Telegram|Signal|支付宝|银行|Codex|终端|PowerShell|命令提示',re.I)
SENSITIVE_PROCESS={'keepass.exe','1password.exe','bitwarden.exe','wechat.exe','weixin.exe','qq.exe','telegram.exe','signal.exe','cmd.exe','powershell.exe','pwsh.exe','windowsterminal.exe','codex.exe','chatgpt.exe'}

def process_name(pid):
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];kernel.OpenProcess.restype=w.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes=[w.HANDLE,w.DWORD,w.LPWSTR,ctypes.POINTER(w.DWORD)]
    kernel.CloseHandle.argtypes=[w.HANDLE]
    handle=kernel.OpenProcess(0x1000,False,pid)
    if not handle:return ''
    try:
        buffer=ctypes.create_unicode_buffer(32768);length=w.DWORD(len(buffer))
        return Path(buffer.value).name.casefold() if kernel.QueryFullProcessImageNameW(handle,0,buffer,ctypes.byref(length)) else ''
    finally:kernel.CloseHandle(handle)

def windows():
    u=ctypes.WinDLL('user32');result=[]
    callback=ctypes.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    u.IsWindowVisible.argtypes=[w.HWND];u.GetWindowThreadProcessId.argtypes=[w.HWND,ctypes.POINTER(w.DWORD)]
    u.GetWindowTextW.argtypes=[w.HWND,w.LPWSTR,ctypes.c_int]
    def visit(handle,_):
        if not u.IsWindowVisible(handle):return True
        title=ctypes.create_unicode_buffer(1024);u.GetWindowTextW(handle,title,1024)
        if not title.value or SENSITIVE.search(title.value):return True
        pid=w.DWORD();u.GetWindowThreadProcessId(handle,ctypes.byref(pid));name=process_name(pid.value)
        if not name or name in SENSITIVE_PROCESS:return True
        result.append({'handle':int(handle),'pid':pid.value,'title':title.value[:180],'process':name})
        return True
    u.EnumWindows(callback(visit),0)
    return result[:70]

def read_window(app):
    import comtypes,comtypes.client
    from PIL import Image,ImageStat
    comtypes.CoInitialize()
    try:
        mod=comtypes.client.GetModule('UIAutomationCore.dll')
        auto=comtypes.client.CreateObject(mod.CUIAutomation,interface=mod.IUIAutomation)
        if app.get('selection'):
            chosen=app['selection']
            current=next((v for v in windows() if v['handle']==chosen.get('handle') and v['pid']==chosen.get('pid') and v['title']==chosen.get('title')),None)
            if not current:raise ValueError('指定窗口已变化、关闭或属于受保护界面，请重新选择')
            root=auto.ElementFromHandle(current['handle'])
            nodes=root.FindAll(4,auto.CreateTrueCondition())
            if nodes.Length>2000:raise ValueError('窗口内容过于复杂，请缩小目标或指定文本文件')
            for i in range(nodes.Length):
                item=nodes.GetElement(i)
                if item.CurrentIsPassword:raise ValueError('窗口含密码控件，本次不采集画面或文字')
                if re.search(r'密码|验证码|转账|支付|银行卡|password|checkout|sign in|log in',item.CurrentName or '',re.I):
                    raise ValueError('窗口出现账户或支付控件，本次不采集画面或文字')
            return capture(root,{'name':current['title']},auto)
        children=auto.GetRootElement().FindAll(2,auto.CreateTrueCondition())
        needles={'哔哩哔哩':('哔哩哔哩','bilibili'),'网易云音乐':('网易云音乐',),
                 'QQ音乐':('qq音乐',),'酷狗音乐':('酷狗',),'画图':('画图',),
                 '媒体播放器':('媒体播放器',),'Solitaire & Casual Games':('solitaire','纸牌'),
                 'Steam':('steam',),'Minecraft Launcher':('minecraft',)}
        if app['name'] not in needles:raise ValueError('这个应用尚未支持窗口读取')
        candidates=[]
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];kernel.OpenProcess.restype=w.HANDLE
        kernel.QueryFullProcessImageNameW.argtypes=[w.HANDLE,w.DWORD,w.LPWSTR,ctypes.POINTER(w.DWORD)]
        kernel.CloseHandle.argtypes=[w.HANDLE]
        process_names={'哔哩哔哩':('哔哩哔哩.exe','bilibili.exe'), '网易云音乐':('cloudmusic.exe',),
                       'QQ音乐':('qqmusic.exe',),'酷狗音乐':('kugou.exe',), '画图':('mspaint.exe','paintapp.exe'),
                       '媒体播放器':('mediaplayer.exe','music.ui.exe'), 'Solitaire & Casual Games':('solitaire.exe','solitairecollection.exe'),
                       'Steam':('steam.exe','steamwebhelper.exe'),'Minecraft Launcher':('minecraftlauncher.exe','minecraft.exe')}
        for i in range(children.Length):
            element=children.GetElement(i);title=element.CurrentName or ''
            if any(n in title.casefold() for n in needles[app['name']]):
                process=kernel.OpenProcess(0x1000,False,element.CurrentProcessId)
                if not process:continue
                try:
                    buffer=ctypes.create_unicode_buffer(32768);length=w.DWORD(len(buffer))
                    if not kernel.QueryFullProcessImageNameW(process,0,buffer,ctypes.byref(length)):continue
                    if Path(buffer.value).name.casefold() not in process_names[app['name']]:continue
                    if element.CurrentNativeWindowHandle:candidates.append(element)
                finally:kernel.CloseHandle(process)
        if len(candidates)!=1:raise ValueError('应用尚未出现或窗口不唯一，请先打开要看的应用')
        return capture(candidates[0],app,auto)
    finally:comtypes.CoUninitialize()

def control_window(request):
    chosen=request.get('selection',{})
    current=next((v for v in windows() if v['handle']==chosen.get('handle') and v['pid']==chosen.get('pid') and v['title']==chosen.get('title')),None)
    if not current:raise ValueError('指定窗口已变化或不可操作，请重新选择')
    action=request.get('action')
    if action not in ('focus','restore','minimize'):raise ValueError('不支持的窗口操作')
    u=ctypes.WinDLL('user32');u.ShowWindow.argtypes=[w.HWND,ctypes.c_int]
    u.SetForegroundWindow.argtypes=[w.HWND];u.SetForegroundWindow.restype=w.BOOL
    u.ShowWindow(current['handle'],6 if action=='minimize' else 9)
    foreground=bool(u.SetForegroundWindow(current['handle'])) if action=='focus' else None
    return {'action':action,'title':current['title'],'requested':True,'foreground_confirmed':foreground}

def capture(root,app,auto):
    from PIL import Image,ImageStat
    handle=root.CurrentNativeWindowHandle
    u=ctypes.WinDLL('user32');g=ctypes.WinDLL('gdi32')
    u.GetWindowRect.argtypes=[w.HWND,ctypes.POINTER(w.RECT)];u.GetWindowRect.restype=w.BOOL
    u.IsIconic.argtypes=[w.HWND];u.IsIconic.restype=w.BOOL
    if u.IsIconic(handle):raise ValueError('应用已最小化，请还原窗口再读取')
    rect=w.RECT();u.GetWindowRect(handle,ctypes.byref(rect));width=rect.right-rect.left;height=rect.bottom-rect.top
    if not (20<width<8000 and 20<height<5000):raise ValueError('窗口尺寸不可用')
    u.GetWindowDC.argtypes=[w.HWND];u.GetWindowDC.restype=w.HDC
    u.ReleaseDC.argtypes=[w.HWND,w.HDC]
    u.PrintWindow.argtypes=[w.HWND,w.HDC,w.UINT];u.PrintWindow.restype=w.BOOL
    g.CreateCompatibleDC.argtypes=[w.HDC];g.CreateCompatibleDC.restype=w.HDC
    g.CreateCompatibleBitmap.argtypes=[w.HDC,ctypes.c_int,ctypes.c_int];g.CreateCompatibleBitmap.restype=w.HBITMAP
    g.SelectObject.argtypes=[w.HDC,w.HGDIOBJ];g.SelectObject.restype=w.HGDIOBJ
    g.GetBitmapBits.argtypes=[w.HBITMAP,w.LONG,ctypes.c_void_p];g.GetBitmapBits.restype=w.LONG
    g.DeleteObject.argtypes=[w.HGDIOBJ];g.DeleteDC.argtypes=[w.HDC]
    dc=u.GetWindowDC(handle);mem=g.CreateCompatibleDC(dc);bitmap=g.CreateCompatibleBitmap(dc,width,height)
    previous=g.SelectObject(mem,bitmap)
    try:
        if not u.PrintWindow(handle,mem,2):raise ValueError('应用不提供可读取的窗口画面')
        size=width*height*4;raw=ctypes.create_string_buffer(size)
        if g.GetBitmapBits(bitmap,size,raw)!=size:raise ValueError('画面读取不完整')
        picture=Image.frombytes('RGB',(width,height),raw.raw,'raw','BGRX')
        if max(ImageStat.Stat(picture).stddev)<2:raise ValueError('应用返回空白画面，请使用网页视图')
        picture.thumbnail((1280,900));output=io.BytesIO();picture.save(output,format='JPEG',quality=82)
    finally:
        g.SelectObject(mem,previous);g.DeleteObject(bitmap);g.DeleteDC(mem);u.ReleaseDC(handle,dc)
    text=[]
    try:
        nodes=root.FindAll(4,auto.CreateTrueCondition())
        for i in range(min(nodes.Length,180)):
            item=nodes.GetElement(i)
            if item.CurrentIsPassword:continue
            name=(item.CurrentName or '').strip()
            if name and name not in text:text.append(name[:150])
    except Exception:pass
    return {'app':app['name'],'title':root.CurrentName,'text':'\n'.join(text)[:7000],
            'image':base64.b64encode(output.getvalue()).decode(),'source':'native_window'}

if __name__=='__main__':
    try:
        app=json.load(sys.stdin)
        result={'windows':windows()} if app.get('mode')=='list' else {'result':control_window(app)} if app.get('mode')=='control' else {'observation':read_window(app)}
        print(json.dumps({'ok':True,**result},ensure_ascii=False))
    except Exception as exc:print(json.dumps({'ok':False,'error':str(exc)},ensure_ascii=False))
