from __future__ import annotations
from dataclasses import dataclass
import math
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

@dataclass(frozen=True)
class Preset:
    number: int
    key: str
    name: str
    group: str
    use: str
    clips: tuple[str,...]

EDIT="動作與速度"
WIPE="遮罩與擦拭"
PIP="畫中畫"
LIGHT="光線與色調"
FRAME="畫框與質感"
PRESETS=[
 Preset(1,"action","動作接剪",EDIT,"用同向彎道的車把和路線對位。",("mountain","switchroad")),
 Preset(2,"graphic","輪框接洞口",EDIT,"找輪框與隧道口的圓形，調整裁切位置再切。",("wheel","exit")),
 Preset(3,"whip","同向甩鏡",EDIT,"以同方向的短移動與模糊蓋過剪點。",("rock_turn","forest")),
 Preset(4,"push","消失點推進",EDIT,"以道路消失點為中心推入，再接另一段向前鏡頭。",("tunnel","gorge")),
 Preset(5,"ramp","加速後入彎",EDIT,"先加速抽過直線，後鏡頭放慢讓彎道動作可見。",("rock_turn","switchback")),
 Preset(6,"triple","短三連切",EDIT,"同一拍組內先路景、接輪框、再回第一人稱。",("forest","switchback","wheel")),
 Preset(7,"diagonal","雙片斜擦",WIPE,"窄羽化斜邊，對照隧道到海岸的方向。",("exit","cliff")),
 Preset(8,"curved","彎邊擦拭",WIPE,"彎曲線沿坡面感向右掠過，適合地形改變。",("exit","cliff")),
 Preset(9,"doors","中開雙門",WIPE,"從中心向兩側展開，保留前方消失點。",("exit","cliff")),
 Preset(10,"iris","圓形虹膜",WIPE,"從畫面中心偏上把下鏡頭放出來。",("exit","cliff")),
 Preset(11,"stripes","三帶交錯掃入",WIPE,"三條長帶以不同起音掃過，建立漸進遮罩。",("exit","cliff")),
 Preset(12,"texture","葉影紋理擦拭",WIPE,"以不規則紋理隱藏硬邊，適合林間鏡頭。",("forest","green_field")),
 Preset(13,"mirror","後視鏡展開",PIP,"保留前路，將下一機位放進後視鏡形狀再展開。",("exit","cliff")),
 Preset(14,"angle","斜角窗旋入",PIP,"一個旋入的斜角窗停在天空區，再進全螢幕。",("lookout","pack")),
 Preset(15,"twoway","上下雙視角",PIP,"短暫同時看見開闊路面和車隊細節。",("sun_trees","pack")),
 Preset(16,"belt","橫帶先露",PIP,"先看見下一鏡的水平線，向上下展開。",("lookout","sunset_ride")),
 Preset(17,"stack","視角錯位堆疊",PIP,"兩個不同畫面進場、停留，再由主畫面放大接回。",("lookout","cliff","rider")),
 Preset(18,"quadrants","四格落位",PIP,"格子分拍出現，用一格填滿畫面結束。",("rock","pack","rider")),
 Preset(19,"luma_up","隧道出口亮區",LIGHT,"以出口的高亮度像素先露出海岸。",("exit","cliff")),
 Preset(20,"luma_down","陰影帶出後鏡",LIGHT,"由林蔭的暗部先露出下一鏡，亮部較晚交接。",("forest","tunnel")),
 Preset(21,"glow","柔光銜接",LIGHT,"剪點附近加短促柔光，沒有反覆閃爍。",("exit","cliff")),
 Preset(22,"leak","暖色漏光",LIGHT,"從邊緣加暖色光，使它順著下一鏡的日落色。",("backlit","sunset_ride")),
 Preset(23,"palette","夕陽色溫接剪",LIGHT,"把相鄰鏡頭的暖色在接點附近對齊。",("gold_open","sunset_ride")),
 Preset(24,"dissolve","交叉溶接",LIGHT,"以乾淨的交叉溶接作為速度與透明度基準。",("cliff","sunset_ride")),
 Preset(25,"film","膠片窗放大",FRAME,"用極細外框保留景物，在下一拍把畫面放滿。",("lookout","pack")),
 Preset(26,"focus","景深窗切換",FRAME,"用柔焦邊緣留住中央主體，再換焦到下一鏡。",("rider","cliff")),
 Preset(27,"horizon","地平線接色",FRAME,"上半先換天空，讓地平線以下稍後接上。",("sunset_sky","sunset_ride")),
 Preset(28,"paper","相紙揭頁",FRAME,"邊緣彎曲帶出另一畫面，留一次輕陰影交代層次。",("lookout","rider")),
 Preset(29,"ripple","短波紋折射",FRAME,"鏡頭交接附近加小幅水平方向折射。",("pack","cliff")),
 Preset(30,"echo","動作殘影接剪",FRAME,"用同鏡頭的前幾幀淡殘影強化掠過感。",("rider","backlit")),
]

def clamp(v):
    return min(1,max(0,v))

def ease(v):
    v=clamp(v)
    return v*v*(3-2*v)

def out(v):
    return 1-(1-clamp(v))**3

def between(t,start,end):
    return clamp((t-start)/(end-start))

def mix(a,b,t):
    return a+(b-a)*t

class Painter:
    def __init__(self,width,height):
        self.w,self.h=width,height
        self.size=(width,height)
        self.full=(0,0,width,height)
        cells=(width//4,height//4)
        self.x,self.y=np.meshgrid(np.linspace(0,1,cells[0],dtype=np.float32),
                                  np.linspace(0,1,cells[1],dtype=np.float32))
        self.visor=[(.115,.309),(.174,.279),(.591,.280),(.774,.320),(.805,.388),
                    (.782,.477),(.715,.529),(.249,.508),(.133,.453),(.103,.373)]
        self.palette_offsets={}
    def mask(self,alpha):
        gray=np.uint8(np.clip(alpha,0,1)*255)
        return Image.fromarray(gray).resize(self.size,Image.Resampling.BILINEAR)
    def poly(self,points):
        m=Image.new("L",self.size)
        ImageDraw.Draw(m).polygon([(x*self.w,y*self.h) for x,y in points],fill=255)
        return m
    def affine_zoom(self,img,s=1,dx=0,dy=0,anchor=(.50,.5)):
        w,h=img.size
        cw,ch=w/s,h/s
        x=min(w-cw,max(0,anchor[0]*w-cw/2+dx*w))
        y=min(h-ch,max(0,anchor[1]*h-ch/2+dy*h))
        return img.resize(self.size,Image.Resampling.BICUBIC,box=(x,y,min(w,x+cw),min(h,y+ch)))
    def picture(self,img,box,angle=0,frame=True):
        x,y,w,h=(round(v) for v in box)
        thumb=ImageOps.fit(img,(w,h),Image.Resampling.BICUBIC,centering=(0.50,0.51))
        if frame:
            ImageDraw.Draw(thumb).rectangle((0,0,w-1,h-1),outline=(224,224,214),width=2)
        thumb=thumb.convert("RGBA").rotate(angle,Image.Resampling.BICUBIC,expand=True) if angle else thumb.convert("RGBA")
        return thumb,(x+(w-thumb.width)//2,y+(h-thumb.height)//2)
    def rect(self,x,y,w,h):
        return (x*self.w,y*self.h,w*self.w,h*self.h)
    def interp_rect(self,a,b,t):
        return tuple(mix(x,y,t) for x,y in zip(a,b))
    def card(self,canvas,img,box,angle=0,frame=True):
        layer,pos=self.picture(img,box,angle,frame)
        canvas.paste(layer,pos,layer)
    def alpha_frame(self,key):
        f=Image.new("RGBA",self.size)
        d=ImageDraw.Draw(f)
        c=(231,225,213,205); thin=max(1,self.w//360)
        if key=="mirror":
            pts=[(x*self.w,y*self.h) for x,y in self.visor]
            d.line(pts+[pts[0]],fill=(19,23,28,210),width=thin*4,joint="curve")
            d.line(pts+[pts[0]],fill=c,width=thin,joint="curve")
        if key=="film":
            d.rectangle((self.w*.12,self.h*.15,self.w*.88,self.h*.85),outline=c,width=thin)
            for t in (.125,.855):
                d.line((self.w*.12,self.h*t,self.w*.175,self.h*t),fill=c,width=thin)
        if key=="twoway":
            d.line((self.w*.065,self.h*.5,self.w*.935,self.h*.5),fill=c,width=thin*2)
        if key=="quadrants":
            d.rectangle((self.w*.07,self.h*.21,self.w*.93,self.h*.80),outline=c,width=thin)
            d.line((self.w*.5,self.h*.21,self.w*.5,self.h*.80),fill=c,width=thin)
            d.line((self.w*.07,self.h*.505,self.w*.93,self.h*.505),fill=c,width=thin)
        if key=="focus":
            for x,y,dx,dy in [(.29,.31,1,1),(.71,.31,-1,1),(.29,.69,1,-1),(.71,.69,-1,-1)]:
                d.line((x*self.w,y*self.h,(x+.065*dx)*self.w,y*self.h),fill=c,width=thin)
                d.line((x*self.w,y*self.h,x*self.w,(y+.034*dy)*self.h),fill=c,width=thin)
        return f

def cut(p,a,b,c,t,read):
    return a if t<1.2 else b

def graphic(p,a,b,c,t,read):
    if t<1.2:
        s=1+.075*ease(between(t,.65,1.2))
        return p.affine_zoom(a,s,anchor=(.42,.54))
    s=1+.10*(1-ease(between(t,1.2,1.8)))
    return p.affine_zoom(b,s,anchor=(.50,.45))

def whip(p,a,b,c,t,read):
    amp=max(0,1-abs(t-1.2)/.24)
    if amp==0:return cut(p,a,b,c,t,read)
    base=a if t<1.2 else b
    shift=(.16 if t<1.2 else -.16)*amp
    s=1+.5*amp
    im=p.affine_zoom(base,s,shift)
    for d in (-.032,.032):
        im=Image.blend(im,p.affine_zoom(base,s,shift+d*amp),.22)
    return im

def push(p,a,b,c,t,read):
    if t<1.2:
        q=ease(between(t,.60,1.2))
        return p.affine_zoom(a,1+.42*q,anchor=(.49,.47))
    q=1-out(between(t,1.2,1.73))
    return p.affine_zoom(b,1+.32*q,anchor=(.49,.47))

def ramp(p,a,b,c,t,read):
    if t<1.2:
        return read(0,t if t<.45 else t+.80*((t-.45)/.75)**2)
    return read(1,1.2+(t-1.2)*.55+.42*((t-1.2)/1.2)**2)

def triple(p,a,b,c,t,read):
    if t<.88:return a
    if t<1.19:return c
    return b

def sweep(p,a,b,start,end,t,shape,lo=-.10,hi=1.10,edge=.035):
    x=between(t,start,end)
    if x==0:return a
    if x==1:return b
    wave=(mix(lo,hi,ease(x))-shape)/edge+.5
    return Image.composite(b,a,p.mask(wave))

def diagonal(p,a,b,c,t,r):
    return sweep(p,a,b,.94,1.43,t,p.x+.26*(p.y-.5),-.17,1.17)

def curved(p,a,b,c,t,r):
    return sweep(p,a,b,.88,1.55,t,p.x+.55*(p.y-.45)**2,-.06,1.25, .045)

def doors(p,a,b,c,t,r):
    return sweep(p,a,b,.87,1.53,t,2*abs(p.x-.5),-.08,1.13)

def iris(p,a,b,c,t,r):
    d=np.sqrt(((p.x-.505)/.84)**2+(p.y-.44)**2)
    return sweep(p,a,b,.82,1.65,t,d,-.06,.91,.035)

def stripes(p,a,b,c,t,r):
    bands=np.floor(np.clip(p.y+.08*(p.x-.5),0,.999)*3)*.20
    return sweep(p,a,b,.82,1.57,t,p.x+bands+.08*(p.y-.5),-.10,1.50)

def texture(p,a,b,c,t,r):
    flecks=.10*np.sin(21*p.y+10*p.x)+.041*np.cos(51*p.y-15*p.x)
    return sweep(p,a,b,.83,1.62,t,.72*p.x+.16*p.y+flecks,-.15,1.08,.032)

def mirror(p,a,b,c,t,r):
    if t<.62:return a
    if t>=1.92:return b
    appear=out(between(t,.62,.90))
    expand=ease(between(t,1.26,1.92))
    scale=.58+.42*appear+7.0*expand
    pts=[(.45+(x-.45)*scale,.40+(y-.40)*scale) for x,y in p.visor]
    m=p.poly(pts).filter(ImageFilter.GaussianBlur(1.25))
    im=Image.composite(b,a,m.point(lambda v:round(v*appear)))
    if expand<.63:
        coords=[(x*p.w,y*p.h) for x,y in pts]
        ImageDraw.Draw(im).line(coords+[coords[0]],fill=(207,206,196),width=2,joint="curve")
    return im

def angle(p,a,b,c,t,r):
    if t<.65:return a
    if t>1.83:return b
    enter=out(between(t,.65,.98))
    full=ease(between(t,1.33,1.83))
    target=p.rect(.17+.72*(1-enter),.31+.09*(1-enter),.69,.46)
    canvas=a.copy()
    p.card(canvas,b,p.interp_rect(target,p.full,full),-9*enter*(1-full),frame=full<.95)
    return canvas

def twoway(p,a,b,c,t,r):
    if t<.64:return a
    if t>=1.80:return b
    q=out(between(t,.64,1.02))
    full=ease(between(t,1.31,1.80))
    split=p.rect(.04,.93-.42*q,.92,.42)
    canvas=a.copy()
    p.card(canvas,b,p.interp_rect(split,p.full,full))
    return canvas

def belt(p,a,b,c,t,r):
    q=ease(between(t,.72,1.85))
    if q==0:return a
    if q==1:return b
    center=.47-.065*math.sin(math.pi*q)
    return Image.composite(b,a,p.mask((.57*q-abs(p.y-center))/.023+.5))

def stack(p,a,b,c,t,r):
    if t<.57:return a
    if t>1.91:return b
    canvas=a.copy()
    s=out(between(t,.57,.93))
    full=ease(between(t,1.40,1.91))
    if full<.83:
        p.card(canvas,c,p.rect(-.67+(.78*s),.22,.61,.43),5*(1-full))
    q=out(between(t,.92,1.25))
    if q>0:
        p.card(canvas,b,p.interp_rect(p.rect(.31+.75*(1-q),.46,.62,.435),p.full,full),-4*(1-full))
    return canvas

def quadrants(p,a,b,c,t,r):
    if t<.68:return a
    if t>1.92:return b
    canvas=a.copy()
    full=ease(between(t,1.40,1.92))
    sources=(c,a,c,b)
    for i,(x,y) in enumerate(((.05,.22),(.51,.22),(.05,.51),(.51,.51))):
        q=out(between(t,.68+i*.12,.88+i*.12))
        if not q:continue
        box=p.rect(x+(i%2-.5)*1.6*(1-q),y,.44,.272)
        if i==3:box=p.interp_rect(box,p.full,full)
        p.card(canvas,sources[i],box,frame=full<.95)
    return canvas

def luma(p,a,b,t,light):
    q=between(t,.78,1.73)
    if q==0:return a
    if q==1:return b
    original=np.asarray(a.convert("L").resize((p.x.shape[1],p.x.shape[0])),dtype=np.float32)/255
    if not light:original=1-original
    w=np.clip((original-(1.02-1.12*ease(q)))/.12,0,1)
    if light:
        radius=np.sqrt(((p.x-.51)/1.26)**2+(p.y-.44)**2)
        w*=np.clip((.04+.77*ease(q)-radius)/.1+.5,0,1)
    return Image.composite(b,a,p.mask(w))

def luma_up(p,a,b,c,t,r):return luma(p,a,b,t,True)
def luma_down(p,a,b,c,t,r):return luma(p,a,b,t,False)

def dissolve(p,a,b,c,t,r):
    return Image.blend(a,b,ease(between(t,.78,1.63)))

def glow(p,a,b,c,t,r):
    v=math.exp(-((t-1.23)/.17)**2)
    source=Image.blend(a,b,ease(between(t,1.01,1.45)))
    return Image.blend(source,Image.new("RGB",p.size,(243,241,224)),.37*v)

def leak(p,a,b,c,t,r):
    weight=math.exp(-((t-1.21)/.24)**2)
    if weight<.003:return cut(p,a,b,c,t,r)
    blend=Image.blend(a,b,ease(between(t,1.02,1.42)))
    x=mix(-.2,1.1,between(t,.85,1.58))
    beam=np.exp(-(((p.x-x)/.38)**2+((p.y-.31)/.77)**2))*weight
    return Image.composite(Image.new("RGB",p.size,(252,149,57)),blend,p.mask(.55*beam))

def palette(p,a,b,c,t,r):
    before=t<1.2
    im=a if before else b
    weight=max(0,1-abs(t-1.2)/.55)
    if not weight:
        return im
    if not p.palette_offsets:
        averages=[]
        for index in (0,1):
            im0=r(index,1.20).resize((88,156),Image.Resampling.BILINEAR)
            pixels=np.asarray(im0,dtype=np.float32).reshape(-1,3)
            y=pixels.mean(axis=1)
            live=pixels[(y>45)&(y<200)]
            averages.append(np.median(live if len(live) else pixels,axis=0))
        # The common chroma target preserves the individual scene's exposure.
        chroma=[v/max(float(np.mean(v)),1) for v in averages]
        target=(chroma[0]+chroma[1])/2
        p.palette_offsets={i:np.clip(target/chroma[i],.84,1.16) for i in (0,1)}
    gains=p.palette_offsets[0 if before else 1]
    lookup=[min(255,max(0,round(x*(1+(gain-1)*weight)))) for gain in gains for x in range(256)]
    return im.point(lookup)


def film(p,a,b,c,t,r):
    if t<.63:return a
    if t>1.91:return b
    canvas=a.copy()
    q=out(between(t,.63,.95))
    f=ease(between(t,1.29,1.91))
    box=p.rect(.12,.16+.21*(1-q),.76,.67)
    p.card(canvas,b,p.interp_rect(box,p.full,f),frame=f<.94)
    return canvas

def focus(p,a,b,c,t,r):
    mid=ease(between(t,.70,1.71))
    if mid==0:return a
    if mid==1:return b
    radius=np.sqrt((p.x-.5)**2+((p.y-.53)*1.24)**2)
    inner=p.mask((.64*(mid+.12)-radius)/.15+.5)
    return Image.composite(b,a.filter(ImageFilter.GaussianBlur(2.2)),inner)

def horizon(p,a,b,c,t,r):
    return sweep(p,a,b,.82,1.65,t,p.y+.03*np.sin(p.x*math.pi),-.07,1.08,.055)

def paper(p,a,b,c,t,r):
    q=between(t,.69,1.72)
    if q==0:return a
    if q==1:return b
    edge=ease(q)*1.28-.13-.09*np.sin(p.y*math.pi)-.12*(p.y-.5)
    base=Image.composite(b,a,p.mask((edge-p.x)/.017+.5))
    shadow=np.exp(-((edge-p.x-.022)/.027)**2)*math.sin(q*math.pi)
    return Image.composite(Image.new("RGB",p.size,(10,11,13)),base,p.mask(.32*shadow))

def ripple(p,a,b,c,t,r):
    d=t-1.2
    if abs(d)>.34:return cut(p,a,b,c,t,r)
    im=Image.blend(a,b,ease(between(t,1.02,1.40)))
    arr=np.asarray(im)
    amp=.016*p.w*math.exp(-((d/.14)**2))
    row=np.arange(p.h)
    offset=np.rint(amp*np.sin(row/p.h*27-40*d)).astype(int)
    x=np.clip(np.arange(p.w)[None,:]+offset[:,None],0,p.w-1)
    return Image.fromarray(arr[row[:,None],x])

def echo(p,a,b,c,t,r):
    index=0 if t<1.2 else 1
    amplitude=max(0,1-abs(t-1.2)/.30)
    current=a if index==0 else b
    if not amplitude:return current
    earlier=r(index,max(0,t-.095))
    return Image.blend(current,earlier,.30*amplitude)

EFFECTS=dict(action=cut,graphic=graphic,whip=whip,push=push,ramp=ramp,triple=triple,
 diagonal=diagonal,curved=curved,doors=doors,iris=iris,stripes=stripes,texture=texture,
 mirror=mirror,angle=angle,twoway=twoway,belt=belt,stack=stack,quadrants=quadrants,
 luma_up=luma_up,luma_down=luma_down,glow=glow,leak=leak,palette=palette,dissolve=dissolve,
 film=film,focus=focus,horizon=horizon,paper=paper,ripple=ripple,echo=echo)
assert len(PRESETS)==len(EFFECTS)==30 and {p.key for p in PRESETS}==set(EFFECTS)
