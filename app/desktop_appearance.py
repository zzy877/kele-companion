"""Optional private portrait cover for the desktop pet; no automatic rig generation."""
import io,math,time
from . import avatar_assets

class PersonalSpriteBank:
    def __init__(self,bank):
        self.bank=bank;self.manifest=bank.manifest;self.picture=None;self.asset='';self.next_check=0;self.clock=0
    def refresh(self):
        if time.monotonic()<self.next_check:return
        self.next_check=time.monotonic()+3
        value=avatar_assets.preferences()
        asset=value['portrait_url'] if value['mode'] in ('portrait','vrm') else ''
        if asset==self.asset:return
        self.asset=asset;self.picture=None
        if asset:
            from PIL import Image
            try:
                raw,_=avatar_assets.read(asset.rsplit('/',1)[1])
                with Image.open(io.BytesIO(raw)) as im:self.picture=im.convert('RGBA').copy()
            except (ValueError,OSError):self.picture=None
    def get(self,*args):return self.bank.get(*args)
    def render(self,clip,index,facing,dt):
        from PIL import Image,ImageOps
        self.refresh();self.clock+=max(0,min(dt,.15))
        original=self.bank.render(clip,index,facing,dt)
        if self.picture is None:return original
        # Gentle motion for a flat picture; never pretend it has imported 3D bones.
        cover=ImageOps.contain(self.picture,original.size)
        result=Image.new('RGBA',original.size)
        result.alpha_composite(cover,((original.width-cover.width)//2,max(0,(original.height-cover.height)//2-round(2*(1+math.sin(self.clock*1.5))))))
        return result
    def close(self):self.bank.close()
