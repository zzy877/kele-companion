"""Continuous clip playback and bounded sprite caching for Kele's vector rig."""
from collections import OrderedDict
import json
import random


GESTURES = ('wave', 'stretch', 'look', 'happy', 'yawn', 'nod', 'hair', 'heart', 'listen', 'ponder', 'explain', 'read', 'reassure', 'sway','greet','settle')
GESTURE_LABELS = {'wave': '挥挥手', 'stretch': '伸个懒腰', 'look': '歪头看看', 'happy': '开心晃晃', 'yawn': '打个哈欠', 'nod':'点点头', 'hair':'理理头发', 'heart':'贴心手势', 'listen':'侧耳听听', 'ponder':'想一会儿', 'explain':'轻轻比划', 'read':'翻翻小书', 'reassure':'轻轻摆手', 'sway':'小小舞步'}
GESTURE_LABELS.update(greet='温柔招呼',settle='放松呼吸')
GESTURES += ('breeze','shoulder')
GESTURE_LABELS.update(breeze='望望窗外',shoulder='松松肩膀')


class PetAnimator:
    """Posture transitions finish before walking; timers pause when the UI pauses."""
    def __init__(self, clips, rng=None):
        self.clips = clips
        self.rng = rng or random.Random()
        self.clip = 'idle'
        self.elapsed = 0.0
        self.seated = False
        self.pending = None
        self.facing = 1
        self.turn_target = 1
        self.calm_for = 0.0
        self.next_gesture = self.rng.uniform(22, 42)
        self.last_gesture = None

    def request(self, name):
        if name not in GESTURES:
            raise ValueError('Unknown gesture: ' + str(name))
        # One requested action replaces a pending one; never builds an unbounded queue.
        self.pending = name

    def _play(self, clip):
        if self.clip != clip:
            self.clip, self.elapsed = clip, 0.0

    def update(self, dt, state, direction=1, distance=0.0):
        dt = min(.15, max(0.0, dt))
        # A foot cycle follows actual travel, including acceleration and pauses.
        self.elapsed += max(0, distance) / 52.0 if self.clip == 'walk' else dt
        duration = self.clips[self.clip]['duration']
        if not self.clips[self.clip].get('loop') and self.elapsed >= duration:
            finished = self.clip
            if finished == 'sitdown': self.seated = True
            if finished == 'standup': self.seated = False
            if finished == 'turn': self.facing = self.turn_target
            if finished in GESTURES: self.last_gesture = finished
            self._play('sit' if self.seated else 'idle')
        if state == 'carried':
            self.pending = None
            # Dragging never changes the posture abruptly; a transition completes normally.
            state = 'waiting'
        walking = state == 'walking'
        focused = state == 'focused'
        self.calm_for = 0 if walking else self.calm_for + dt
        if focused:
            self.pending = None
        if not walking and not focused and state != 'waiting':
            self.next_gesture -= dt
            if self.next_gesture <= 0 and self.clip in ('idle', 'sit') and not self.pending:
                options = [name for name in GESTURES if name != self.last_gesture and name in self.clips]
                self.pending = self.rng.choice(options)
                self.next_gesture = self.rng.uniform(24, 48)
        if self.clip not in ('idle', 'sit', 'walk'):
            return self.frame()
        if self.pending and not focused:
            if self.seated:
                self._play('standup')
            else:
                name, self.pending = self.pending, None
                self._play(name)
                self.next_gesture = self.rng.uniform(24, 48)
            return self.frame()
        if walking:
            if self.seated:
                self._play('standup')
            elif direction != self.facing:
                self.turn_target = direction
                self._play('turn')
            else:
                self._play('walk')
        elif self.seated:
            self._play('sit')
        elif focused or self.calm_for > 4.5:
            self._play('sitdown')
        else:
            self._play('idle')
        return self.frame()

    def frame(self):
        clip = self.clips[self.clip]
        progress = self.elapsed / clip['duration']
        if clip.get('loop'): progress %= 1
        else: progress = min(1, progress)
        index = min(clip['frames'] - 1, int(progress * (clip['frames'] if clip.get('loop') else clip['frames'] - 1)))
        facing = self.turn_target if self.clip == 'turn' and progress >= .5 else self.facing
        return self.clip, index, facing

    @property
    def can_move(self):
        return self.clip == 'walk' and not self.seated and not self.pending


class SpriteBank:
    """Fixed framing prevents size jumps. Keep only recently used Tk images in memory."""
    def __init__(self, directory, factor, tk_images=True):
        self.directory = directory
        self.manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
        self.factor = factor
        self.tk_images = tk_images
        self.atlases = OrderedDict()
        self.cache = OrderedDict()
        self.max_frames = 112
        self.last_clip = None
        self.last_raw = None
        self.blend_from = None
        self.blend_elapsed = .16

    def get(self, clip, index, facing=1):
        from PIL import Image, ImageOps, ImageTk
        key = clip, index, facing
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        if clip not in self.atlases:
            with Image.open(self.directory / (clip + '.png')) as image:
                self.atlases[clip] = image.convert('RGBA')
            while len(self.atlases) > 3:
                _, old = self.atlases.popitem(last=False)
                old.close()
        self.atlases.move_to_end(clip)
        m = self.manifest; w, h = m['width'], m['height']; col = index % m['columns']; row = index // m['columns']
        frame = self.atlases[clip].crop((col*w, row*h, (col+1)*w, (row+1)*h))
        frame.thumbnail((round(196*self.factor), round(273*self.factor)), Image.Resampling.LANCZOS)
        if facing < 0: frame = ImageOps.mirror(frame)
        # Windows color-key mode needs a clean silhouette instead of dark fringe pixels.
        frame.putalpha(frame.getchannel('A').point(lambda alpha: 255 if alpha >= 104 else 0))
        result = ImageTk.PhotoImage(frame) if self.tk_images else frame
        self.cache[key] = result
        while len(self.cache) > self.max_frames: self.cache.popitem(last=False)
        return result

    def render(self, clip, index, facing, dt):
        """Short fades soften interrupted poses without changing the shared framing."""
        from PIL import Image
        image = self.get(clip, index, facing)
        if clip != self.last_clip:
            self.blend_from = self.last_raw
            self.blend_elapsed = 0.0
            self.last_clip = clip
        self.blend_elapsed += min(.15, max(0, dt))
        if self.blend_from is not None and self.blend_elapsed < .16:
            progress = self.blend_elapsed / .16
            progress = progress * progress * (3 - 2 * progress)
            image = Image.blend(self.blend_from, image, progress)
            image.putalpha(image.getchannel('A').point(lambda alpha: 255 if alpha >= 104 else 0))
        else:
            self.blend_from = None
        self.last_raw = image
        return image

    def close(self):
        self.cache.clear()
        for atlas in self.atlases.values(): atlas.close()
        self.atlases.clear()
