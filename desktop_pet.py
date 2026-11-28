"""Transparent desktop character, motion model and unified control center."""
from __future__ import annotations

import ctypes
from ctypes import wintypes as wt
from dataclasses import dataclass
import os
from pathlib import Path
import random
import time


@dataclass(frozen=True)
class Bounds:
    left: int
    top: int
    right: int
    bottom: int


def clamp_position(x, y, width, height, area):
    return (max(area.left, min(x, max(area.left, area.right - width))),
            max(area.top, min(y, max(area.top, area.bottom - height))))


def work_areas():
    """Use monitor work areas, excluding taskbars; support negative monitor coordinates."""
    areas = []
    class MonitorInfo(ctypes.Structure):
        _fields_ = [('size', wt.DWORD), ('monitor', wt.RECT), ('work', wt.RECT), ('flags', wt.DWORD)]
    try:
        callback_type = ctypes.WINFUNCTYPE(wt.BOOL, wt.HANDLE, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)
        get_info = ctypes.windll.user32.GetMonitorInfoW
        get_info.argtypes = [wt.HANDLE, ctypes.POINTER(MonitorInfo)]
        @callback_type
        def collect(handle, *_):
            info = MonitorInfo(); info.size = ctypes.sizeof(info)
            if get_info(handle, ctypes.byref(info)):
                r = info.work; areas.append(Bounds(r.left, r.top, r.right, r.bottom))
            return True
        ctypes.windll.user32.EnumDisplayMonitors(None, None, collect, 0)
    except (AttributeError, OSError):
        pass
    return areas


def nearest_area(x, y, areas):
    if not areas:
        return Bounds(0, 0, 1920, 1040)
    def distance(area):
        dx = max(area.left - x, 0, x - area.right)
        dy = max(area.top - y, 0, y - area.bottom)
        return dx * dx + dy * dy
    return min(areas, key=distance)


class PetMotion:
    """Motion is bounded and time based; dragging and mouse proximity take precedence."""
    def __init__(self, x, y, width, height, area, roaming=True, rng=None):
        self.area, self.width, self.height = area, width, height
        self.x, self.y = clamp_position(x, y, width, height, area)
        self.roaming = roaming
        self.rng = rng or random.Random()
        self.state = 'resting'
        self.direction = 1
        self.target = self.x
        self.remaining = 2.5
        self.focus_until = 0
        self.dragging = False
        self.speed = 52.0
        self.trip_time = 0.0
        self.trip_start = self.x

    def wander(self):
        self.roaming = True
        available = max(0, self.area.right - self.area.left - self.width)
        if available < 4:
            self.rest(); self.roaming = True; return
        # Prefer a visible trip, even when starting near the edge.
        distance = self.rng.uniform(min(90, available), min(390, max(90, available)))
        self.direction = -1 if self.x > self.area.left + available * .55 else 1
        if self.rng.random() < .2: self.direction *= -1
        target = max(self.area.left, min(self.x + self.direction * distance, self.area.right - self.width))
        if abs(target - self.x) < 20:
            target = self.area.left if self.x > self.area.left + available / 2 else self.area.right - self.width
        self.target = target
        self.direction = 1 if self.target >= self.x else -1
        self.state = 'walking'
        self.trip_start, self.trip_time = self.x, 0.0

    def rest(self, seconds=10):
        self.state = 'resting'; self.remaining = seconds; self.target = self.x

    def step(self, dt, now, pointer_near=False):
        dt = max(0.0, min(float(dt), .15))  # Do not jump after sleep or a stalled UI frame.
        if self.dragging:
            self.state = 'carried'; return
        if now < self.focus_until:
            self.state = 'focused'; return
        if not self.roaming:
            self.state = 'resting'; return
        if pointer_near:
            self.state = 'waiting'; return
        if self.state == 'waiting':
            self.rest(2)
        if self.state == 'focused':
            self.rest(3)
        if self.state == 'walking':
            self.trip_time += dt
            distance = abs(self.target - self.trip_start)
            ramp = min(.4, distance / self.speed)
            duration = distance / self.speed + ramp
            t = min(duration, self.trip_time)
            if self.trip_time >= duration:
                self.x = self.target; self.rest(self.rng.uniform(6, 16))
            else:
                if t < ramp:
                    u = t / ramp
                    travelled = self.speed * ramp * (u**3 - .5*u**4)
                elif t > duration - ramp:
                    u = (duration - t) / ramp
                    travelled = distance - self.speed * ramp * (u**3 - .5*u**4)
                else:
                    travelled = self.speed * (t - ramp / 2)
                self.x = self.trip_start + self.direction * travelled
        else:
            self.remaining -= dt
            if self.remaining <= 0: self.wander()
        self.x, self.y = clamp_position(self.x, self.y, self.width, self.height, self.area)


class DesktopPet:
    KEY = '#010203'

    def __init__(self, owner, root: Path, preferences):
        import tkinter as tk
        from PIL import ImageTk
        from pet_animation import PetAnimator, SpriteBank
        self.tk, self.owner, self.root, self.preferences = tk, owner, root, preferences
        self.window = tk.Toplevel(owner.ui)
        self.window.title('可乐 · 桌面角色')
        self.window.overrideredirect(True)
        self.window.configure(bg=self.KEY)
        self.window.attributes('-transparentcolor', self.KEY)
        self.window.attributes('-topmost', bool(preferences.get('topmost', True)))
        self.size = preferences.get('pet_size', 'medium')
        if self.size not in ('small', 'medium', 'large'): self.size = 'medium'
        self.factor = {'small': .8, 'medium': 1.0, 'large': 1.2}[self.size]
        self.width, self.height = round(220 * self.factor), round(320 * self.factor)
        self.canvas = tk.Canvas(self.window, width=self.width, height=self.height, bg=self.KEY, highlightthickness=0, bd=0)
        self.canvas.pack()
        self.sprites = SpriteBank(root / 'web/pet-motion-v4', self.factor, tk_images=False)
        from app.desktop_appearance import PersonalSpriteBank
        self.sprites = PersonalSpriteBank(self.sprites)
        self.animator = PetAnimator(self.sprites.manifest['clips'])
        self.image_class = ImageTk.PhotoImage
        self.rendered = self.image_class(self.sprites.get('idle', 0))
        self.figure = self.canvas.create_image(self.width // 2, self.height - 7, anchor='s', image=self.rendered)
        areas = work_areas() or [Bounds(0, 0, owner.ui.winfo_screenwidth(), owner.ui.winfo_screenheight() - 40)]
        x, y = preferences.get('x', areas[0].right - self.width - 35), preferences.get('y', areas[0].bottom - self.height - 8)
        area = nearest_area(x + self.width / 2, y + self.height / 2, areas)
        self.motion = PetMotion(x, y, self.width, self.height, area, preferences.get('roaming', True))
        self.last_tick = time.monotonic(); self.next_blink = self.last_tick + 4; self.blink_until = 0
        self.next_area_check = 0; self.next_save = self.last_tick + 5
        self.visible = True; self.drag_origin = None; self.balloon_until = 0; self.center = None
        self.public_state = {}
        self.window.geometry(f'{self.width}x{self.height}+0+0')
        self.window.update_idletasks()
        self._native_style()
        self.place()
        self.canvas.bind('<ButtonPress-1>', self.drag_start)
        self.canvas.bind('<B1-Motion>', self.drag_move)
        self.canvas.bind('<ButtonRelease-1>', self.drag_end)
        self.canvas.bind('<Double-Button-1>', lambda _: owner.open_chat())
        self.canvas.bind('<Button-3>', self.context_menu)
        self.window.bind('<Escape>', lambda _: self.rest())
        self.say('我出来走走～', 4)
        self.tick()

    def _native_style(self):
        user = ctypes.windll.user32
        user.GetParent.argtypes = [wt.HWND]; user.GetParent.restype = wt.HWND
        self.hwnd = user.GetParent(self.window.winfo_id()) or self.window.winfo_id()
        getter = user.GetWindowLongPtrW; setter = user.SetWindowLongPtrW
        getter.argtypes = [wt.HWND, ctypes.c_int]; getter.restype = ctypes.c_ssize_t
        setter.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]; setter.restype = ctypes.c_ssize_t
        setter(self.hwnd, -20, getter(self.hwnd, -20) | 0x80 | 0x08000000)  # tool window, no activation

    def place(self):
        user = ctypes.windll.user32
        user.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
        user.SetWindowPos(self.hwnd, None, round(self.motion.x), round(self.motion.y), 0, 0, 0x0015)

    def pointer_near(self):
        pointer = wt.POINT()
        if not ctypes.windll.user32.GetCursorPos(ctypes.byref(pointer)): return False
        m = self.motion
        return m.x - 30 <= pointer.x <= m.x + self.width + 30 and m.y - 20 <= pointer.y <= m.y + self.height + 20

    def save(self):
        self.preferences.update(x=round(self.motion.x), y=round(self.motion.y), roaming=self.motion.roaming, pet_size=self.size)
        self.owner.save_preferences()

    def show(self):
        self.visible = True; self.window.deiconify(); self.place()

    def hide(self):
        self.visible = False; self.window.withdraw(); self.save()

    def drag_start(self, event):
        self.motion.dragging = True
        self.drag_origin = (event.x_root - self.motion.x, event.y_root - self.motion.y)

    def drag_move(self, event):
        if not self.drag_origin: return
        area = nearest_area(event.x_root, event.y_root, work_areas())
        self.motion.area = area
        self.motion.x, self.motion.y = clamp_position(event.x_root - self.drag_origin[0], event.y_root - self.drag_origin[1], self.width, self.height, area)
        self.place()

    def drag_end(self, _):
        self.drag_origin = None; self.motion.dragging = False
        self.motion.rest(7); self.save()

    def wander(self):
        self.owner.show()
        self.motion.focus_until = 0; self.motion.wander(); self.save(); self.say('散一小会儿步。')

    def rest(self):
        self.motion.focus_until = 0
        self.motion.roaming = False; self.motion.rest(); self.save(); self.say('坐一会儿，陪着你。')

    def focus(self):
        self.motion.focus_until = time.monotonic() + 25 * 60
        self.say('安静陪你专注 25 分钟。', 5)

    def perform(self, name):
        from pet_animation import GESTURE_LABELS
        self.motion.focus_until = 0
        self.motion.rest(self.sprites.manifest['clips'][name]['duration'] + 6)
        self.animator.request(name)
        self.owner.show()
        self.say(GESTURE_LABELS[name] + '。', 2)

    def home(self):
        self.owner.show()
        area = self.motion.area
        self.motion.x, self.motion.y = clamp_position(area.right - self.width - 25, area.bottom - self.height - 5, self.width, self.height, area)
        self.motion.rest(5); self.place(); self.save(); self.say('我在这里。')

    def say(self, text, seconds=3):
        self.canvas.delete('balloon')
        # Speech is a UI hint, never inserted into the actual conversation history.
        label = self.canvas.create_text(self.width // 2, 8, anchor='n', width=self.width-22, text=text, fill='#765d4b', font=('Microsoft YaHei', 8), tags='balloon')
        bounds = self.canvas.bbox(label)
        bubble = self.canvas.create_rectangle(5, 3, self.width - 5, bounds[3]+6, fill='#fff8ee', outline='#d8c4ac', tags='balloon')
        self.canvas.tag_lower(bubble, label)
        self.balloon_until = time.monotonic() + seconds

    def open_toolbox(self):
        toolbox = self.owner.data_path / 'desktop-companion/toolbox'
        toolbox.mkdir(exist_ok=True, parents=True); os.startfile(str(toolbox))

    def open_tool(self, name):
        path = self.owner.data_path / 'desktop-companion/toolbox' / name
        if path.is_file(): os.startfile(str(path))
        else: self.say('这个工具暂时找不到了。')

    def context_menu(self, event):
        menu = self.tk.Menu(self.window, tearoff=False, font=('Microsoft YaHei', 9))
        for label, command in [('和我聊聊', self.owner.open_chat), ('视频通话', self.owner.open_video_call), ('打开可乐控制中心', self.control_center),
                               ('散散步', self.wander), ('坐一会儿', self.rest), ('安静陪我专注', self.focus),
                               ('回到角落', self.home), ('打开旧版工具箱', self.open_toolbox), ('收进托盘', self.owner.hide)]:
            menu.add_command(label=label, command=command)
        from pet_animation import GESTURE_LABELS
        gestures = self.tk.Menu(menu, tearoff=False, font=('Microsoft YaHei', 9))
        for name, label in GESTURE_LABELS.items():
            gestures.add_command(label=label, command=lambda value=name: self.perform(value))
        menu.add_cascade(label='可乐的小动作', menu=gestures)
        try: menu.tk_popup(event.x_root, event.y_root)
        finally: menu.grab_release()

    def control_center(self):
        tk = self.tk
        if self.center and self.center.winfo_exists():
            self.center.deiconify(); self.center.lift(); return
        window = tk.Toplevel(self.owner.ui); self.center = window
        window.title('可乐 · 控制中心'); window.configure(bg='#faf5ed'); window.resizable(False, False)
        icon = self.owner.data_path / 'icons/kola.ico'
        if icon.exists(): window.iconbitmap(str(icon))
        body = tk.Frame(window, bg='#faf5ed'); body.pack(padx=24, pady=20, fill='both', expand=True)
        tk.Label(body, text='可乐的小世界', bg='#faf5ed', fg='#654d3f', font=('Microsoft YaHei', 17)).pack(anchor='w')
        tk.Label(body, text='聊天、桌面陪伴和原来的工具，都在这里。', bg='#faf5ed', fg='#927e6b', font=('Microsoft YaHei', 9)).pack(anchor='w', pady=(5,16))
        self.center_status = tk.Label(body, text=self.owner.server_state, bg='#eee7da', fg='#776351', wraplength=390, font=('Microsoft YaHei', 9), padx=12, pady=10)
        self.center_status.pack(fill='x', pady=(0,14))
        def button(parent, label, command, primary=False):
            return tk.Button(parent, text=label, command=command, bg='#6d816d' if primary else '#fffdf8', fg='#fffdf8' if primary else '#6d5747',
                             activebackground='#e9e0d3', relief='flat', font=('Microsoft YaHei', 10), cursor='hand2', padx=13, pady=9)
        main_actions=tk.Frame(body,bg='#faf5ed');main_actions.pack(fill='x',pady=(0,12))
        button(main_actions, '和可乐聊聊 ↗', self.owner.open_chat, True).pack(side='left',expand=True,fill='x',padx=3)
        button(main_actions, '视频通话 ↗', self.owner.open_video_call, True).pack(side='left',expand=True,fill='x',padx=3)
        grid = tk.Frame(body, bg='#faf5ed'); grid.pack(fill='x')
        for i, (label, command) in enumerate([('出来散步', self.wander), ('坐一会儿', self.rest), ('专注陪伴', self.focus), ('回到角落', self.home)]):
            button(grid,label,command).grid(row=i//2,column=i%2,sticky='ew',padx=3,pady=3)
        grid.columnconfigure(0,weight=1);grid.columnconfigure(1,weight=1)
        tk.Label(body,text='可乐的小动作',bg='#faf5ed',fg='#927e6b',font=('Microsoft YaHei',9)).pack(anchor='w',pady=(12,5))
        gestures = tk.Frame(body,bg='#faf5ed'); gestures.pack(fill='x')
        for name,label in [('wave','挥手'),('stretch','伸懒腰'),('nod','点头'),('hair','理头发'),('heart','贴心')]:
            tk.Button(gestures,text=label,command=lambda value=name:self.perform(value),bg='#fffdf8',fg='#6d5747',
                      relief='flat',font=('Microsoft YaHei',9),cursor='hand2',padx=5,pady=8).pack(side='left',expand=True,fill='x',padx=2)
        tk.Label(body,text='形象大小',bg='#faf5ed',fg='#927e6b',font=('Microsoft YaHei',9)).pack(anchor='w',pady=(16,5))
        sizes=tk.Frame(body,bg='#faf5ed');sizes.pack(fill='x')
        for key,label in [('small','小巧'),('medium','舒适'),('large','大一点')]:
            button(sizes,label,lambda value=key:self.resize(value)).pack(side='left',expand=True,fill='x',padx=3)
        tk.Label(body,text='原来的语音与工具',bg='#faf5ed',fg='#927e6b',font=('Microsoft YaHei',9)).pack(anchor='w',pady=(16,5))
        tools=tk.Frame(body,bg='#faf5ed');tools.pack(fill='x')
        for i,(label,name) in enumerate([('语音对话','可乐·语音对话.lnk'),('换声音','可乐·换声音.lnk'),('调声音','可乐·调声音.lnk'),('检查语音','可乐·诊断.lnk')]):
            button(tools,label,lambda value=name:self.open_tool(value)).grid(row=i//2,column=i%2,sticky='ew',padx=3,pady=3)
        tools.columnconfigure(0,weight=1);tools.columnconfigure(1,weight=1)
        button(body,'查看全部工具和旧指南',self.open_toolbox).pack(fill='x',pady=(8,0))
        button(body,'显示 / 找回桌面可乐',self.owner.show).pack(fill='x',pady=(8,0))
        tk.Label(body,text='拖动角色可移动 · 双击聊天 · 右键可暂停走动',bg='#faf5ed',fg='#a18b76',font=('Microsoft YaHei',8)).pack(pady=(14,0))
        window.protocol('WM_DELETE_WINDOW',window.withdraw)
        window.update_idletasks()
        area = nearest_area(self.motion.x,self.motion.y,work_areas())
        width,height=window.winfo_reqwidth(),window.winfo_reqheight()
        x,y=clamp_position(area.left+(area.right-area.left-width)//2,area.top+(area.bottom-area.top-height)//2,width,height,area)
        user = ctypes.windll.user32
        handle = user.GetParent(window.winfo_id()) or window.winfo_id()
        user.SetWindowPos(handle, None, int(x), int(y), 0, 0, 0x0015)
        window.lift()

    def resize(self, value):
        if value == self.size: return
        self.save(); self.preferences['pet_size']=value; self.owner.save_preferences()
        # Rebuild just the avatar; backend, tray and chat windows keep running.
        self.owner.events.put(('resize-pet', None))

    def tick(self):
        now=time.monotonic();dt=now-self.last_tick;self.last_tick=now
        if now>=self.next_area_check:
            areas=work_areas()
            self.motion.area=nearest_area(self.motion.x+self.width/2,self.motion.y+self.height/2,areas)
            self.motion.x,self.motion.y=clamp_position(self.motion.x,self.motion.y,self.width,self.height,self.motion.area)
            self.next_area_check=now+2
        if self.visible:
            before = self.motion.x
            pointer_near = self.pointer_near()
            if self.motion.state != 'walking' or self.animator.can_move or self.motion.dragging or now < self.motion.focus_until or pointer_near:
                self.motion.step(dt,now,pointer_near)
            clip,index,facing = self.animator.update(dt,self.motion.state,self.motion.direction,abs(self.motion.x-before))
            self.rendered = self.image_class(self.sprites.render(clip,index,facing,dt))
            self.canvas.itemconfigure(self.figure,image=self.rendered)
            self.canvas.coords(self.figure,self.width//2,self.height-7)
            self.place()
        if now>=self.balloon_until:self.canvas.delete('balloon')
        if now>=self.next_save:
            self.save();self.next_save=now+8
        if self.center and self.center.winfo_exists():self.center_status.configure(text=self.owner.server_state)
        self.public_state={'x':round(self.motion.x),'y':round(self.motion.y),'width':self.width,'height':self.height,
                           'state':self.motion.state,'roaming':self.motion.roaming,'visible':self.visible,'transparent':True,'size':self.size,
                           'bounds':self.motion.area.__dict__.copy()}
        self.public_state.update(animation=self.animator.clip, frame=self.animator.frame()[1], animation_version=4)

    def destroy(self):
        self.save()
        if self.center and self.center.winfo_exists():self.center.destroy()
        self.window.destroy()
        self.sprites.close()
