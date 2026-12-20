"""One shared matte needs consistent silhouette and paint against two backgrounds."""
from bisect import bisect_left,bisect_right
import base64
from collections import Counter
from dataclasses import replace
import hashlib
from io import BytesIO
from itertools import combinations
from math import ceil

from PIL import Image,ImageFilter
from playwright.sync_api import sync_playwright

from geometry import error,magnitude,pixel_delta,read_rgb

MAX_PAIR_TRIALS=6


def pixels(image, level):
    alpha=image.getchannel("A")
    return {(x,y) for y in range(alpha.height) for x in range(alpha.width)
            if alpha.getpixel((x,y))>=level}


def box_inside(box, bounds):
    return box and all(((box[i]>=bounds[i]) if i<2 else (box[i]<=bounds[i])) for i in range(4))


def fit_pixel(a,b,bg_a,bg_b,direction,norm,lookup=None):
    """Solve alpha from background change; estimate foreground only after that."""
    if a==bg_a and b==bg_b:
        return (0,0,0,0)
    trans=sum((o-p)*v for o,p,v in zip(a,b,direction))/norm
    center=round(255*(1-trans))
    radius=min(12,1+ceil(510*sum(map(abs,direction))/norm)) if lookup else 2
    if center < -radius or center > 255+radius:
        return None
    choices=[]
    for alpha in range(max(1,center-radius),min(255,center+radius)+1):
        cs=[]
        residuals=[]
        for i,(u,v,bu,bv) in enumerate(zip(a,b,bg_a,bg_b)):
            f=round((255*(u+v)-(255-alpha)*(bu+bv))/(2*alpha))
            f=max(0,min(255,f))
            if lookup:
                one,two=lookup[0][i][alpha],lookup[1][i][alpha]
                lo=max(bisect_left(one,u),bisect_left(two,v))
                hi=min(bisect_right(one,u),bisect_right(two,v))
                if lo<hi:
                    f=max(lo,min(hi-1,f))
                else:
                    values={max(0,min(255,k)) for row,value in ((one,u),(two,v))
                            for x in (bisect_left(row,value),bisect_right(row,value))
                            for k in (x-1,x)}
                    f=min(values,key=lambda c:(max(abs(one[c]-u),abs(two[c]-v)),
                                                abs(one[c]-u)+abs(two[c]-v),abs(c-f),c))
                residuals.extend((abs(one[f]-u),abs(two[f]-v)))
            else:
                residuals.extend((abs(round((alpha*f+(255-alpha)*bu)/255)-u),
                                  abs(round((alpha*f+(255-alpha)*bv)/255)-v)))
            cs.append(f)
        choices.append((max(residuals),sum(residuals),abs(alpha-center),-alpha,tuple(cs)+(alpha,)))
        if not any(residuals) and alpha==center:
            break
    if center<=radius and max(abs(x-y) for x,y in zip(a+b,bg_a+bg_b))<=2:
        choices.append((2,sum(abs(x-y) for x,y in zip(a+b,bg_a+bg_b)),abs(center),0,(0,0,0,0)))
    best=min(choices) if choices else None
    return best[-1] if best and best[0]<=2 else None


def common_matte(a,b,art_a,art_b,bg_a,bg_b,lookup=None):
    """Return original-coordinate boxes and one PNG only when the evidence agrees."""
    direction=tuple(x-y for x,y in zip(bg_a,bg_b))
    norm=sum(x*x for x in direction)
    if max(map(abs,direction))<36:
        return None
    am,bm=pixels(a,96),pixels(b,96)
    if not am or not bm:
        return None
    amx,amy=map(min,zip(*am))
    bmx,bmy=map(min,zip(*bm))
    left=bmx-amx
    top=bmy-amy
    alignments=[]
    for dy in range(top-1,top+2):
        for dx in range(left-1,left+2):
            shifted={(x-dx,y-dy) for x,y in bm}
            iou=len(am & shifted)/len(am | shifted)
            if iou>=.88:
                alignments.append((1-iou,abs(dx)+abs(dy),dy,dx))
    core_a=a.getchannel("A").filter(ImageFilter.MinFilter(3))
    core_b=b.getchannel("A").filter(ImageFilter.MinFilter(3))
    for _,_,dy,dx in sorted(alignments)[:3]:
        x0,y0,r,bottom=max(0,-dx),max(0,-dy),min(a.width,b.width-dx),min(a.height,b.height-dy)
        box_a=(x0,y0,r,bottom)
        box_b=(x0+dx,y0+dy,r+dx,bottom+dy)
        if not (box_inside(a.getbbox(),box_a) and box_inside(b.getbbox(),box_b)):
            continue
        out=Image.new("RGBA",(r-x0,bottom-y0))
        anchors=0
        correct=True
        for y in range(y0,bottom):
            for x in range(x0,r):
                p,q=(x,y),(x+dx,y+dy)
                va,vb=art_a.getpixel(p),art_b.getpixel(q)
                pixel=fit_pixel(va,vb,bg_a,bg_b,direction,norm,lookup)
                if pixel is None:
                    correct=False
                    break
                if core_a.getpixel(p)>=240 and core_b.getpixel(q)>=240:
                    if pixel[3]==255 and max(abs(u-v) for u,v in zip(va,vb))>2:
                        correct=False  # Physically opaque paint should not vary across views.
                        break
                    if pixel[3]>=240:
                        anchors+=1
                out.putpixel((x-x0,y-y0),pixel)
            if not correct:
                break
        ink=out.getbbox()
        if (correct and anchors>=12 and ink and ink[0]>0 and ink[1]>0 and
                ink[2]<out.width and ink[3]<out.height):
            return out,box_a,box_b,anchors
    return None


def add(box,local):
    return tuple(box[i%2]+v for i,v in enumerate(local))


def uniform(patch):
    return patch.getpixel((0,0)) if all(lo==hi for lo,hi in patch.getextrema()) else None


def visible_score(reference, image):
    d=pixel_delta(reference,image)
    return error(d),image.width*image.height-magnitude(d).histogram()[0]


def data_uri(image):
    stream=BytesIO()
    image.save(stream,format="PNG")
    return "data:image/png;base64,"+base64.b64encode(stream.getvalue()).decode("ascii")


def blend_atlas(chromium, backgrounds):
    """Measure actual 8-bit browser mixing; each pixel is (foreground, alpha)."""
    ramp=Image.new("RGBA",(256,256))
    ramp.putdata([(x,x,x,y) for y in range(256) for x in range(256)])
    page=chromium.new_page(viewport={"width":512,"height":256},device_scale_factor=1,offline=True)
    try:
        page.set_content('<body style="margin:0;display:flex"></body>')
        page.evaluate("""async ([src,backgrounds])=>{
          for(const rgb of backgrounds){
            const tile=document.createElement('div'),image=new Image();
            tile.style.cssText='width:256px;height:256px;background:rgb('+rgb.join(',')+')';
            image.style.cssText='display:block;width:256px;height:256px';
            image.src=src; document.body.append(tile); tile.append(image);
            await image.decode();
          }
        }""",[data_uri(ramp),backgrounds])
        image=Image.open(BytesIO(page.screenshot(animations="disabled"))).convert("RGB")
        return [[tuple(channel.crop((0,y,256,y+1)).tobytes() for y in range(256))
                 for channel in image.crop((x,0,x+256,256)).split()] for x in (0,256)]
    finally:
        page.close()


def propose(kit,proof,browser,proposals,diagnostics):
    """At most one high-confidence pair, sampled inside proven quiet windows."""
    count=Counter(p.asset for p in proposals if p.residual)
    eligible=sorted((p for p in proposals if p.residual and count[p.asset]==1),
                    key=lambda p:(-p.strength,p.scene,p.box))[:12]
    views={}
    def snapshot(scene):
        if scene not in views:
            v=proof["views"][scene+"/native"]
            views[scene]=(read_rgb(kit/v["reference"]),read_rgb(kit/v["render"]))
        return views[scene]
    considered=0
    diagnostics["eligible_placements"]=len(eligible)
    for a,b in combinations(eligible,2):
        boxes=(a.residual[-1],b.residual[-1])
        left,top,right,bottom=boxes[0]
        x,y,r,d=boxes[1]
        if a.scene==b.scene and left<r+2 and right>x-2 and top<d+2 and bottom>y-2:
            continue
        if any(abs(x-y)>3 for x,y in zip(a.image.size,b.image.size)):
            continue
        ra,ba=snapshot(a.scene)
        rb,bb=snapshot(b.scene)
        bg_a,bg_b=uniform(ba.crop(boxes[0])),uniform(bb.crop(boxes[1]))
        if bg_a is None or bg_b is None or max(abs(x-y) for x,y in zip(bg_a,bg_b))<36:
            continue
        considered+=1
        diagnostics["candidate_pairs"]=considered
        refs=(ra.crop(boxes[0]),rb.crop(boxes[1]))
        masks=[]
        for p,(x0,y0,r,bottom) in zip((a,b),boxes):
            padded=Image.new("RGBA",(r-x0,bottom-y0))
            padded.paste(p.image,(p.box[0]-x0,p.box[1]-y0))
            masks.append(padded)
        if common_matte(*masks,*refs,bg_a,bg_b):
            with sync_playwright() as pw,pw.chromium.launch(executable_path=browser) as chromium:
                table=blend_atlas(chromium,(bg_a,bg_b))
                calibrated=common_matte(*masks,*refs,bg_a,bg_b,table)
            if calibrated:
                image,aa,ab,anchors=calibrated
                digest=hashlib.sha256(str(image.size).encode()+image.tobytes()).hexdigest()[:12]
                linked=[replace(p,box=add(box,crop),image=image,asset="residual-joint-"+digest)
                        for p,box,crop in zip((a,b),boxes,(aa,ab))]
                return linked,(a,b),{"strong_core_pixels":anchors}
            diagnostics["reason"]="The browser-calibrated composite could not establish one matte"
            break  # Only one calibrated native comparison per search.
        diagnostics["reason"]="Silhouette or paint could not establish one enclosed matte"
        if considered>=MAX_PAIR_TRIALS:
            break
    return None
