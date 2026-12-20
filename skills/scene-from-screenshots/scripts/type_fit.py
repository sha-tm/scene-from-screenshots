"""Bounded browser typography trials. Text and layout are not rasterized."""
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
from statistics import median
from pathlib import Path
import tempfile
import io
from time import perf_counter

from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

from geometry import collateral, error, magnitude, pixel_delta, read_rgb, scene_capture
from graphic_fit import path_ok, require, target
from trial import read_json, run_trial, save_state
from type_paint import infer_ink

MAX_GROUPS = 3
MAX_MEMBERS = 12
MAX_FONTS = 6
MAX_VIEWS = 8
MAX_SHAPES = 72
FINALISTS = 24
RADIUS = 8
ZERO = (None,0,0,None,0,0)


@dataclass(frozen=True)
class Group:
    name: str
    members: tuple
    fonts: tuple
    alignments: tuple
    allow_wrap: bool


def definitions(data):
    groups=data.get("type_groups",[])
    require(isinstance(groups,list) and len(groups)<=MAX_GROUPS,"Too many typography groups")
    declared=data.get("fonts",{})
    scenes={s["id"] for s in data["scenes"] if s.get("reference") and s.get("layout","fixed")=="fixed"}
    out=[]
    seen=set()
    for entry in groups:
        name=entry["id"]
        require(path_ok(name) and "/" not in name and name not in seen,"Invalid or duplicate typography ID")
        seen.add(name)
        fonts=entry.get("fonts",list(declared))
        require(isinstance(fonts,list) and len(fonts)<=MAX_FONTS and len(set(fonts))==len(fonts)
                and all(f in declared for f in fonts),"Typography candidates must be declared bundled fonts")
        alignment=entry.get("alignments",[])
        require(isinstance(alignment,list) and all(a in ("left","center","right") for a in alignment),
                "Invalid typography alignment")
        members=tuple((item["scene"],item["layer"]) for item in entry["instances"])
        require(1<=len(members)<=MAX_MEMBERS and len(set(members))==len(members),"Invalid typography members")
        require(all(s in scenes and path_ok(p) for s,p in members),
                "Typography needs authored layers in reference-backed fixed scenes")
        for s,p in members:
            target(data,s,p)
        wrap=entry.get("allow_wrap",False)
        require(type(wrap) is bool,"allow_wrap must be boolean")
        out.append(Group(name,members,tuple(fonts),tuple(dict.fromkeys(alignment)),wrap))
    return out


def hash_rgb(image):
    return hashlib.sha256(image.tobytes()).hexdigest()


def ink_coverage(reference, original, fitted, background, box):
    """Measure stroke mass only on a credibly flat, already matched backdrop."""
    l,t,r,b=box
    guard=(max(0,l-RADIUS),max(0,t-RADIUS),
           min(reference.width,r+RADIUS),min(reference.height,b+RADIUS))
    back=background.crop(guard)
    if any(hi-lo>10 for lo,hi in back.getextrema()):
        return {"status":"unverified","reason":"Backdrop is not flat"}
    channels=[magnitude(pixel_delta(img.crop(guard),back)) for img in (reference,original,fitted)]
    source_ink=channels[0].point(lambda x:255 if x>=24 else 0).getbbox()
    if (source_ink is None or any(x<=0 for x in source_ink[:2]) or
            source_ink[2]>=back.width or source_ink[3]>=back.height):
        return {"status":"unverified","reason":"Screenshot ink is not isolated in the local guard"}
    source,before,after=[error(channel.point(lambda x:x if x>=4 else 0)) for channel in channels]
    if source < 1000:
        return {"status":"unverified","reason":"Too little attributable screenshot ink"}
    return {"status":"verified","before_error_ratio":round(abs(before-source)/source,8),
            "after_error_ratio":round(abs(after-source)/source,8)}


def expanded(manifest):
    result={}
    def walk(scene,nodes,prefix=""):
        for n in nodes:
            path=prefix+n["id"]
            result[scene,path]=n
            walk(scene,n.get("children",[]),path+"/")
    for s in manifest["scenes"]:
        walk(s["id"],s["layers"])
    return result


JS_STATE = r"""([paths,facts]) => {
  const elements=[...document.querySelectorAll('[data-layer]')];
  const geometry=elements.map(n=>[n.dataset.layer,...['x','y','width','height'].map(k=>n.getBoundingClientRect()[k])]);
  const text=paths.map(path=>{
    const n=elements.find(n=>n.dataset.layer===path), c=getComputedStyle(n), r=n.getBoundingClientRect();
    const label=n.querySelector('[data-live-label]')||n;
    const range=document.createRange(); range.selectNodeContents(label);
    const rects=[...range.getClientRects()].filter(s=>s.width>0&&s.height>0);
    const lineCount=new Set(rects.map(k=>Math.round((k.top+k.bottom)/2))).size;
    const overflow=Math.max(0,...rects.flatMap(k=>[r.left-k.left,r.top-k.top,k.right-r.right,k.bottom-r.bottom]));
    const raw=label.textContent;
    let breaks=[];
    const leaf=label.firstChild;
    const multi=lineCount>1 && leaf?.nodeType===3 && leaf===label.lastChild;
    if (multi) {
      // Check word starts first. Expand to graphemes only when a word itself
      // wraps (e.g. CJK). Compare break indices, not just number of lines.
      const words=[...raw.matchAll(/\S+/gu)];
      const line=(index,length)=>{
        range.setStart(leaf,index); range.setEnd(leaf,index+length);
        return [...range.getClientRects()].filter(r=>r.width>0)
          .map(k=>Math.round((k.top+k.bottom)/2));
      };
      let previous;
      for(const token of words) {
        const rows=line(token.index,token[0].length);
        if(new Set(rows).size>1) {
          for(const {segment,index} of new Intl.Segmenter(undefined,{granularity:'grapheme'}).segment(token[0])) {
            const row=line(token.index+index,segment.length)[0];
            if(row===undefined) continue;
            if(previous!==undefined && row!==previous) breaks.push(token.index+index);
            previous=row;
          }
        } else if(rows.length) {
          if(previous!==undefined && rows[0]!==previous) breaks.push(token.index);
          previous=rows[0];
        }
      }
    }
    const tracking=facts?Math.max(...raw.split(/\r?\n/).map(line=>
        [...new Intl.Segmenter(undefined,{granularity:'grapheme'}).segment(line)].filter(x=>x.segment.trim()).length)):0;
    return [raw,parseFloat(c.fontSize),parseFloat(c.lineHeight)||null,lineCount,overflow,
        parseFloat(c.letterSpacing)||0,parseFloat(c.wordSpacing)||0,breaks,tracking,facts&&/\S[ \t\u00a0]+\S/u.test(raw)];
  });
  return {geometry,text};
}"""


def same_layout(before, after, allow_wrap, template=False, range_guard=True):
    if after["geometry"]!=before["geometry"]:
        return False
    for was,now in zip(before["text"],after["text"]):
        if was[0]!=now[0] or not now[3] or (not allow_wrap and (now[3],now[7])!=(was[3],was[7])):
            return False
        # A shape may overhang before its baseline offset is fitted.
        if range_guard and now[4]>max(2,was[4]+.01)+(RADIUS if template else 0):
            return False
    return True


def ink_inside(after,hidden,state,path):
    box=next(b[1:] for b in state["geometry"] if b[0]==path)
    x,y,w,h=box
    ink=magnitude(pixel_delta(after,hidden)).getbbox()
    return ink and (ink[0]>=x and ink[1]>=y and ink[2]<=x+w and ink[3]<=y+h)

def checked_region(reference, original, fitted, hidden, hidden_after):
    require(not collateral(original,fitted,hidden,hidden_after),
            "Typography changed paint outside the live glyphs")
    box=ImageChops.lighter(magnitude(pixel_delta(original,hidden)),
                           magnitude(pixel_delta(fitted,hidden_after))).getbbox()
    if not box:
        return None
    l,t,r,b=box
    area=(r-l)*(b-t)
    before=pixel_delta(original,reference).crop(box)
    after=pixel_delta(fitted,reference).crop(box)
    return {"box":[l,t,r-l,b-t],"before_rgb_mae":round(error(before)/(area*3),8),
            "after_rgb_mae":round(error(after)/(area*3),8),
            "before_changed_pixels":area-magnitude(before).histogram()[0],
            "after_changed_pixels":area-magnitude(after).histogram()[0],
            "ink_weight":ink_coverage(reference,original,fitted,hidden,box)}


def weight_regresses(region):
    ink=(region or {}).get("ink_weight",{})
    return ink.get("status")=="verified" and ink["after_error_ratio"]>ink["before_error_ratio"]


def variation(node, base, shape, dx=0, dy=0, ink=None):
    font, size, leading, align, tracking, word = shape
    result=dict(node)
    config=dict(node.get("typography") or {})
    if font:
        result["font"]=font
    if size:
        config["size"]=round(base[1]+size,2)
    if leading:
        config["leading"]=round((base[2] or 1.2*base[1])+leading,2)
    if tracking:
        config["tracking"]=round(base[5]+tracking,4)
    if word:
        config["word_spacing"]=round(base[6]+word,4)
    if dx:
        config["x"]=config.get("x",0)+dx
    if dy:
        config["y"]=config.get("y",0)+dy
    if align:
        config["align"]=align
    if ink:
        config["ink"]=ink
    if config or font:
        result["typography"]=config
    return result


class View:
    def __init__(self, stack, chromium, kit, proof, key, paths, nodes, renderer, wrap):
        self.key=key
        self.scene=key.split("/",1)[0]
        self.reference=read_rgb(kit/proof["reference"])
        self.original=read_rgb(kit/proof["render"])
        self.page,self._snap=stack.enter_context(
            scene_capture(chromium,kit,self.scene,self.reference))
        self.full_captures=0
        self.clipped_captures=0
        self.font_cache={}
        require(hash_rgb(self.snap())==hash_rgb(self.original),f"Unstable typography baseline: {key}")
        self.paths=paths
        self.nodes=[nodes[self.scene,p] for p in paths]
        require(all(n["kind"] in {"text","button"} for n in self.nodes),"Typography only accepts live text or buttons")
        self.base=self.page.evaluate(JS_STATE,[paths,True])
        self.wrap=wrap
        self.font_rejections=0
        self.layout_rejections=0
        self.ink_rejections=0
        self.proof_rejections=dict(rgb=0,changed_pixels=0,clipped_ink=0,collateral=0)
        self.renderer=renderer
        self.original_markup=self.page.evaluate("""paths=>paths.map(p=>
            document.querySelector('[data-layer="'+p+'"]').outerHTML)""",paths)
        self.cdp=self.page.context.new_cdp_session(self.page)
        for domain in ("DOM","CSS"):
            self.cdp.send(domain+".enable")
        self.hide()
        self.under=self.snap()
        self.reset()
        selected=[box[1:] for box in self.base["geometry"] if box[0] in paths]
        pad=RADIUS+4
        x=max(0,int(min(b[0] for b in selected))-pad)
        y=max(0,int(min(b[1] for b in selected))-pad)
        r=min(self.reference.width,int(max(b[0]+b[2] for b in selected)+1)+pad)
        b=min(self.reference.height,int(max(b[1]+b[3] for b in selected)+1)+pad)
        require(r>x and b>y,"Typography group is outside the visible viewport")
        self.clip=(x,y,r,b)
        self.clip_under=self.under.crop(self.clip)
        self.clip_before=self.original.crop(self.clip)
        self.clip_ref=self.reference.crop(self.clip)
        delta=pixel_delta(self.original,self.reference)
        self.baseline_error=error(delta)
        self.baseline_changed=self.reference.width*self.reference.height-magnitude(delta).histogram()[0]

    def snap(self):
        self.full_captures+=1
        return self._snap()

    def clipped(self):
        x,y,r,b=self.clip
        self.clipped_captures+=1
        data=self.page.screenshot(animations="disabled",
                                  clip={"x":x,"y":y,"width":r-x,"height":b-y})
        return Image.open(io.BytesIO(data)).convert("RGB")

    def write(self, markup):
        self.page.evaluate("""([paths,markup])=>paths.forEach((p,i)=>{
            const old=document.querySelector('[data-layer="'+p+'"]');
            const t=document.createElement('template'); t.innerHTML=markup[i];
            old.replaceWith(t.content.firstElementChild);
        })""",[self.paths,markup])

    def reset(self):
        self.write(self.original_markup)

    def hide(self):
        self.page.evaluate("""paths=>paths.forEach(p=>{
            const n=document.querySelector('[data-layer="'+p+'"]');
            for(const prop of ['color','text-decoration-color','-webkit-text-stroke-color'])
                n.style.setProperty(prop,'transparent','important');
            n.style.setProperty('text-shadow','none','important');
        })""",self.paths)

    def face_ok(self,font):
        if not font:
            return True
        document=self.cdp.send("DOM.getDocument")["root"]["nodeId"]
        for p in self.paths:
            name=self.cdp.send("DOM.querySelector",{"nodeId":document,"selector":f'[data-layer="{p}"]'})["nodeId"]
            faces=self.cdp.send("CSS.getPlatformFontsForNode",{"nodeId":name})["fonts"]
            used=[f for f in faces if f["glyphCount"]]
            expected=self.page.locator(f'[data-layer="{p}"]').get_attribute("data-font-postscript")
            if not used or not all(f["isCustomFont"] and (not expected or
                    f.get("postScriptName")==expected) for f in used):
                return False
        return True

    def valid(self, *, template=False):
        state=self.page.evaluate(JS_STATE,[self.paths,False])
        return same_layout(self.base,state,self.wrap,template)

    def clipping_guard(self, after, required=False):
        if len(self.paths)!=1:
            return not required,False
        state=self.page.evaluate(JS_STATE,[self.paths,False])
        path=self.paths[0]
        # A box can legitimately sit flush against the canvas while its text
        # is much smaller. Canvas clearance belongs to the live run, not to
        # the transparent layout rectangle around it.
        styles=self.page.evaluate("""([path,width,height,force])=>{
            const target=document.querySelector('[data-layer="'+path+'"]');
            const label=target.querySelector('[data-live-label]')||target;
            const range=document.createRange(); range.selectNodeContents(label);
            const rects=[...range.getClientRects()].filter(r=>r.width>0&&r.height>0);
            const away=rects.length>0&&rects.every(
                r=>Math.min(r.left,r.top,width-r.right,height-r.bottom)>=0);
            const descendants=[...target.querySelectorAll('[data-live-label]')];
            const nodes=[...descendants,target];
            for(let p=target.parentElement;p;p=p.parentElement)nodes.push(p);
            const hasClip=n=>{
                const c=getComputedStyle(n);
                if(c.clipPath!=='none'||c.maskImage!=='none'||c.clip!=='auto'||
                   /paint|strict|content/.test(c.contain))return true;
                // The kit's standard viewport clip is not an authored text
                // clip. Tight native screenshots often have no spare margin.
                if(n.matches('.scene.fixed')&&c.overflowX==='hidden'&&c.overflowY==='hidden')
                    return false;
                return c.overflowX!=='visible'||c.overflowY!=='visible';
            };
            if(!force&&!nodes.some(hasClip))return null;
            window.__unclipProbe=nodes.map(n=>[n,n.getAttribute('style')]);
            for(const n of nodes)
                for(const [prop,val] of [['overflow','visible'],['clip','auto'],['clip-path','none'],
                    ['mask-image','none'],['-webkit-mask-image','none'],['contain','none']])
                    n.style.setProperty(prop,val,'important');
            return {away};
        }""",[path,after.width,after.height,required])
        if styles is None:
            return True,False
        try:
            if not styles["away"] or state!=self.page.evaluate(JS_STATE,[self.paths,False]):
                return False,True
            return hash_rgb(after)==hash_rgb(self.snap()),True
        finally:
            self.page.evaluate("""()=>{for(const [n,s] of window.__unclipProbe)
                if(s===null)n.removeAttribute('style');else n.setAttribute('style',s);
                delete window.__unclipProbe}""")

    def paint_guesses(self, image):
        result={}
        for path,x,y,w,h in self.base["geometry"]:
            if path not in self.paths:
                continue
            l,t,r,b=self.clip
            box=(max(0,int(x)-l-3),max(0,int(y)-t-3),
                 min(r-l,int(x+w+1)-l+3),min(b-t,int(y+h+1)-t+3))
            if box[2]-box[0]<8 or box[3]-box[1]<8:
                continue
            result[self.scene,path]=infer_ink(image.crop(box),self.clip_ref.crop(box),
                                             self.clip_under.crop(box))
        return result

    def candidate(self,shape,dx=0,dy=0,*,verify=False,inks=None,settle=False):
        markup=[]
        try:
            for path,node,metrics in zip(self.paths,self.nodes,self.base["text"]):
                changed=variation(node,metrics,shape,dx,dy,(inks or {}).get((self.scene,path)))
                prefix=path.rpartition("/")[0]
                markup.append(self.renderer.render([changed],prefix))
        except ValueError:
            self.layout_rejections+=1
            return None
        try:
            self.write(markup)
            font=shape[0]
            if font and font not in self.font_cache:
                self.page.evaluate("""async paths => {
                    await Promise.all(paths.map(p=>{
                        const n=document.querySelector('[data-layer="'+p+'"]'), c=getComputedStyle(n);
                        return document.fonts.load([c.fontStyle,c.fontWeight,c.fontSize,c.fontFamily].join(" "), n.textContent)
                            .catch(()=>[]);
                    }));
                    await document.fonts.ready;
                }""",self.paths)
                self.font_cache[font]=self.face_ok(font)
            if font and not self.font_cache[font]:
                self.font_rejections+=1
                return None
            safe=self.valid(template=not verify)
            if not safe:
                state=self.page.evaluate(JS_STATE,[self.paths,False])
                if not (len(self.paths)==1 and same_layout(
                        self.base,state,self.wrap,range_guard=False)):
                    self.layout_rejections+=1
                    return None
            if not verify:
                return self.clipped()
            if settle:
                self.page.evaluate("""() => Promise.race([
                    new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))),
                    new Promise(resolve => setTimeout(resolve,120))
                ])""")
            after=self.snap()
            delta=pixel_delta(after,self.reference)
            score=error(delta)
            count=self.reference.width*self.reference.height-magnitude(delta).histogram()[0]
            if score>self.baseline_error or count>self.baseline_changed:
                self.proof_rejections["rgb"]+=int(score>self.baseline_error)
                self.proof_rejections["changed_pixels"]+=int(count>self.baseline_changed)
                return None
            clipping_ok,guarded=self.clipping_guard(after,required=not safe)
            if not clipping_ok:
                self.proof_rejections["clipped_ink"]+=1
                self.layout_rejections+=1
                return None
            self.hide()
            hidden=self.snap()
            if not safe and not ink_inside(after,hidden,state,self.paths[0]):
                self.proof_rejections["clipped_ink"]+=1
                self.layout_rejections+=1
                return None
            try:
                region=checked_region(self.reference,self.original,after,self.under,hidden)
            except ValueError:
                self.proof_rejections["collateral"]+=1
                return None
            if guarded and region is not None:
                region["requires_fresh_clipping_check"]=True
            if weight_regresses(region):
                self.ink_rejections+=1
                # A small raster delta can occur when Blink repaints an
                # edited element versus a new document. Never accept it on
                # those pixels: leave this near-exact candidate to the strict
                # fresh reload/ink check below.
                # This threshold nominates only a close exploratory
                # candidate for a fresh repaint, not a proof tolerance.
                # Large visible stroke mismatches stay rejected.
                if region["after_rgb_mae"] > .01*region["before_rgb_mae"]:
                    return None
                region["requires_fresh_ink_check"]=True
            return score-self.baseline_error,count-self.baseline_changed,hash_rgb(after),region
        finally:
            self.reset()


class Proxy:
    def __init__(self, view, image):
        paint=magnitude(pixel_delta(image,view.clip_under))
        before=magnitude(pixel_delta(view.clip_before,view.clip_under)).getbbox()
        self.box=paint.getbbox()
        if not self.box or not before:
            raise ValueError("Typography template paints no attributable ink")
        left,top,right,bottom=self.box
        w,h=image.size
        self.roi=(max(0,min(left,before[0])-RADIUS),max(0,min(top,before[1])-RADIUS),
                  min(w,max(right,before[2])+RADIUS),min(h,max(bottom,before[3])+RADIUS))
        self.under=view.clip_under.crop(self.roi)
        self.ref=view.clip_ref.crop(self.roi)
        self.baseline=error(pixel_delta(view.clip_before.crop(self.roi),self.ref))
        self.text=image.crop(self.box)
        self.mask=paint.crop(self.box).point(lambda p:255 if p else 0)

    def score(self,x,y):
        l,t,r,b=self.box
        work=self.under.copy()
        work.paste(self.text,(l+x-self.roi[0],t+y-self.roi[1]),self.mask)
        return error(pixel_delta(work,self.ref))-self.baseline


def shift_options(proxies):
    scores={}
    def measure(x,y):
        if max(abs(x),abs(y))<=RADIUS and (x,y) not in scores:
            scores[x,y]=(sum(c.score(x,y) for c in proxies),abs(x)+abs(y),x,y)
    for x in range(-RADIUS,RADIUS+1,2):
        for y in range(-RADIUS,RADIUS+1,2):
            measure(x,y)
    for _,_,x,y in sorted(scores.values())[:3]:
        for ox in (-1,0,1):
            for oy in (-1,0,1):
                measure(x+ox,y+oy)
    return sorted(scores.values())[:3]


# The hint is limited to simple left-to-right runs. The general browser
# search below works independently of these optional raster matches.
JS_SPACING_GLYPHS = r"""paths => paths.map(path=>{
  const n=document.querySelector('[data-layer="'+path+'"]');
  const label=n.querySelector('[data-live-label]')||n;
  const leaf=label.firstChild, raw=label.textContent;
  if (getComputedStyle(n).direction!=='ltr' || leaf?.nodeType!==3 ||
      leaf!==label.lastChild || !/^[\x20-\x7e’\n\r]+$/u.test(raw)) return null;
  const words=[...raw.matchAll(/[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)*/g)];
  const first=words[0], next=words[1];
  if (!first || first[0].length<3) return null;
  const r=document.createRange(), start=first.index;
  const bounds = index => {
      if (!/[A-Za-z0-9]/.test(raw[index])) return null;
      r.setStart(leaf,index); r.setEnd(leaf,index+1);
      const q=r.getBoundingClientRect();
      return [index-start,q.left,q.top,q.right,q.bottom];
  };
  return [bounds(start),bounds(start+1),bounds(start+first[0].length-1),
          next && raw.slice(start+first[0].length,next.index)===' ' ? bounds(next.index) : null];
})"""


def quantize(value,axis):
    step=.25 if axis==0 else .5
    limit=1 if axis==0 else 2
    return min(limit,max(-limit,round(value/step)*step))


def spacing_guesses(view,track_ok,words_ok):
    if not (track_ok or words_ok):
        return []
    glyphs=view.page.evaluate(JS_SPACING_GLYPHS,view.paths)
    paint=magnitude(pixel_delta(view.original,view.under))
    reference=magnitude(pixel_delta(view.reference,view.under))
    w,h=paint.size
    out=[]

    def match(glyph,aim=None):
        if not glyph:
            return None
        index,l,t,r,b=glyph
        l,t,r,b=max(0,int(l)),max(0,int(t)),min(w,int(r+.999)),min(h,int(b+.999))
        if r-l<3 or b-t<6:
            return None
        # Do not let a neighboring glyph at a Range boundary dominate a
        # proposal. This interior signature is never used as final proof.
        l+=1
        r-=1
        cropped=paint.crop((l,t,r,b))
        ink=cropped.getbbox()
        total=error(cropped)
        if not ink or total<1000:
            return None
        l0,t0,r0,b0=ink
        kernel=cropped.crop(ink)
        shifted=lambda x,y:(l+l0+x,t+t0+y,l+r0+x,t+b0+y)
        scores=[]
        x0,y0=aim if aim else (0,0)
        for x in range(x0-RADIUS,x0+RADIUS+1):
            for y in range(y0-(1 if aim else RADIUS),y0+(1 if aim else RADIUS)+1):
                box=shifted(x,y)
                if box[0]<0 or box[1]<0 or box[2]>w or box[3]>h:
                    continue
                a=reference.crop(box)
                scores.append((error(pixel_delta(kernel,a)),abs(x-x0)+abs(y-y0),x,y))
        if not scores:
            return None
        loss,_,x,y=min(scores)
        remote=[s[0] for s in scores if abs(s[2]-x)+abs(s[3]-y)>2]
        if loss>.4*total or (remote and min(remote)-loss<.08*total):
            return None
        return index,x,y

    for parts in glyphs:
        if not parts:
            continue
        first,second,late,next_word=parts
        initial=match(first)
        if not initial:
            continue
        index,x,y=initial
        # Probe the second letter first, and use further in-word ink to
        # stabilize a fractional estimate. Never move individual glyphs.
        same_line=lambda g:g and abs(g[2]-first[2])<2
        within=[match(g,(x,y)) for g in (second,late) if same_line(g)]
        drift=[(i-index,(a-x)/(i-index)) for i,a,_ in (v for v in within if v) if i>index]
        if not drift:
            continue
        # The second glyph gives a quick check; the longest comparable run
        # yields the least quantized estimate of fractional tracking.
        tracking=max(drift)[1] if track_ok else 0
        gap=match(next_word,(x,y)) if words_ok and same_line(next_word) else None
        word=gap[1]-x-tracking*(gap[0]-index) if gap else 0
        out.append((quantize(tracking,0),quantize(word,1)))
        break  # One sufficiently isolated representative run per view.
    return out


def optimize(views, group, progress=lambda _:None):
    started=perf_counter()
    seen=set()
    ranking=[]
    fallback_or_layout=0
    verified_cache={}
    first=None
    metrics=[m for v in views.values() for m in v.base["text"]]
    track_ok=all(m[8]>=5 for m in metrics)
    words_ok=all(m[9] for m in metrics)
    anchors=[]
    for view in views.values():
        guesses=spacing_guesses(view,track_ok,words_ok)
        anchors.extend(guesses)

    def cost(shape):
        return abs(shape[1])+abs(shape[2])+abs(shape[4])+abs(shape[5])

    def probe(shape):
        nonlocal fallback_or_layout
        if shape in seen or len(seen)>=MAX_SHAPES:
            return
        seen.add(shape)
        templates=[]
        for view in views.values():
            im=view.candidate(shape)
            if im is None:
                fallback_or_layout+=1
                return
            try:
                templates.append(Proxy(view,im))
            except ValueError:
                fallback_or_layout+=1
                return
        for gain,distance,dx,dy in shift_options(templates):
            if shape!=ZERO or dx or dy:
                ranking.append((gain, distance+cost(shape), shape,dx,dy))

    def rank(row):
        return row[0],row[1],str(row[2]),row[3:]

    def verify(candidate,inks=None,*,settle=False):
        nonlocal first
        _,_,shape,dx,dy=candidate
        key=(shape,dx,dy,tuple(sorted((inks or {}).items())),settle)
        if key in verified_cache:
            return verified_cache[key]
        values={}
        for name,view in views.items():
            score=view.candidate(shape,dx,dy,verify=True,inks=inks,settle=settle)
            if score is None:
                break
            values[name]=score
        answer=None
        if len(values)==len(views) and sum(x[0] for x in values.values())<0:
            answer=(sum(x[0] for x in values.values()),sum(x[1] for x in values.values()),
                    shape,dx,dy,{name:x[2] for name,x in values.items()},
                    {name:x[3] for name,x in values.items()},inks or {})
            if first is None:
                first={"seconds":round(perf_counter()-started,3),"shift_px":[dx,dy],
                       "tracking_delta_px":shape[4],"word_spacing_delta_px":shape[5],
                       "status":"browser verified only; not an accepted kit"}
                progress(first)
        verified_cache[key]=answer
        return answer

    probe(ZERO)
    early=min(ranking,key=rank) if ranking else None
    if early:
        verify(early)

    for face in (None,*group.fonts):
        for size in (0,-3,3,-1,1):
            probe((face,size,0,None,0,0))
    if track_ok:
        for delta in (-.5,.5,-.25,.25):
            probe((*ZERO[:4],delta,0))
    if words_ok:
        for delta in (-1,1,-.5,.5):
            probe((*ZERO[:4],0,delta))
    if track_ok and words_ok:
        for a,b in ((-.25,-1),(-.25,1),(.25,-1),(.25,1),(-.5,-1),(-.5,1),(.5,-1),(.5,1)):
            probe((*ZERO[:4],a,b))
    # In each view the first stable glyph anchors the raster; later residuals
    # can seed tracking/gap together. A shape never wins on those hints alone.
    if anchors:
        tracking,word=(quantize(median([a[i] for a in anchors]), i) for i in range(2))
        probe((*ZERO[:4],tracking if track_ok else 0,word if words_ok else 0))
    best=list(dict.fromkeys(x[2] for x in sorted(ranking,key=rank)))[:6]
    for face,size,leading,align,track,word in best[:3]:
        for delta in (-.25,.25) if track_ok else ():
            probe((face,size,leading,align,quantize(track+delta,0),word))
        for delta in (-.5,.5) if words_ok else ():
            probe((face,size,leading,align,track,quantize(word+delta,1)))
        for candidate_alignment in group.alignments:
            probe((face,size,leading,candidate_alignment,track,word))
    for ds,dl in ((0,-2),(0,2),(-1,-2),(1,2),(-1,0),(1,0)):
        for face,size,leading,align,track,word in best:
            probe((face,size+ds,leading+dl,align,track,word))

    ordered=sorted(ranking,key=rank)
    per_face={}
    for candidate in ordered:
        per_face.setdefault(candidate[2][0],candidate)
    left=[x for x in ordered if x[2]==ZERO][:3]
    for selector in (lambda s:s[4] and not s[5], lambda s:s[5] and not s[4], lambda s:s[4] and s[5]):
        candidate=next((x for x in ordered if selector(x[2])),None)
        if candidate:
            left.append(candidate)
    reserved=list(dict.fromkeys(left+list(per_face.values())))
    primary=ordered[:FINALISTS-len(reserved)]
    finalists=list(dict.fromkeys(([early] if early else [])+primary+reserved+ordered))[:FINALISTS-4]
    verified=[answer for candidate in finalists if (answer:=verify(candidate))]

    def final_rank(x):
        return x[0],x[1],cost(x[2])+abs(x[3])+abs(x[4]),x[2][0] is not None,str(x[2]),x[3:5]

    if finalists:
        best_verified=min(verified,key=final_rank) if verified else None
        if not best_verified or any(v and v["after_changed_pixels"] for v in best_verified[6].values()):
            shape,xx,yy=best_verified[2:5] if best_verified else ordered[0][2:]
            res=[]
            # Repaint nearby subpixel positions cheaply. Whole-frame proof
            # remains reserved for the few best, including fractional axes.
            for ox,oy in ((-.5,0),(.5,0),(0,-.5),(0,.5),(-.25,0),(.25,0),(0,-.25),(0,.25),
                          (-.5,-.5),(-.5,.5),(.5,-.5),(.5,.5)):
                x,y=xx+ox,yy+oy
                if max(abs(x),abs(y))>RADIUS:
                    continue
                proposals=[(v,v.candidate(shape,x,y)) for v in views.values()]
                if any(im is None for v,im in proposals):
                    continue
                gain=0
                try:
                    gain=sum(Proxy(v,im).score(0,0) for v,im in proposals)
                except ValueError:
                    continue
                res.append((gain,abs(x)+abs(y),shape,x,y))
            fine=sorted(res,key=rank)[:4]
            finalists.extend(fine)
            verified.extend(answer for candidate in fine if (answer:=verify(candidate)))
    verified.sort(key=final_rank)
    # A short accuracy-only polish: calibrate solid ink only where all views
    # of each member agree, then recheck nearby fractional glyph phases.
    best=verified[0] if verified else None
    paint_trials=[]
    if not best or any(v and v["after_changed_pixels"] for v in best[6].values()):
        shape,x,y=best[2:5] if best else (ZERO,0,0)
        proposals={}
        for view in views.values():
            im=view.candidate(shape,x,y)
            if im is not None:
                for key,calibration in view.paint_guesses(im).items():
                    proposals.setdefault(key,[]).append(calibration)
        for key,values in proposals.items():
            matching=sum(v.scene==key[0] for v in views.values())
            color=values[0][0]
            accepted=bool(color and len(values)==matching and all(v[0]==color for v in values))
            paint_trials.append({"scene":key[0],"layer":key[1],"ink":color if accepted else None,
                                 "basis":values[0][1] if len(set(values))==1 else "Captures disagree"})
        inks={(x["scene"],x["layer"]):x["ink"] for x in paint_trials if x["ink"]}
        proposals=[]
        for ox,oy in ((0,0),(-.125,0),(.125,0),(0,-.125),(0,.125),
                      (-.125,-.125),(-.125,.125),(.125,-.125),(.125,.125),
                      (-.0625,0),(.0625,0),(0,-.0625),(0,.0625)):
            xx,yy=x+ox,y+oy
            if max(abs(xx),abs(yy))>RADIUS:
                continue
            for palette in (None,inks) if inks else (None,):
                if (not ox and not oy and not palette) or (palette and (abs(ox)>.125 or abs(oy)>.125)):
                    continue
                previews=[(v,v.candidate(shape,xx,yy,inks=palette)) for v in views.values()]
                if any(im is None for v,im in previews):
                    continue
                try:
                    gain=sum(Proxy(v,im).score(0,0) for v,im in previews)
                except ValueError:
                    continue
                proposals.append(((gain,abs(xx)+abs(yy),shape,xx,yy),palette))
        ranked=sorted(proposals,key=lambda x:rank(x[0]))
        if inks and not any(p for _,p in ranked[:3]):
            match=next((x for x in ranked if x[1]),None)
            if match:
                ranked=[*ranked[:2],match,*ranked[2:]]
        for hypothesis,palette in ranked[:3]:
            answer=verify(hypothesis,palette)
            if answer:
                verified.append(answer)
    # Only if the normal search found no safe fit: preserve coupled sign
    # diversity, or check position alone for an underdetermined run.
    rescue_finalists=0
    rescue=[]
    if not verified:
        if track_ok and words_ok:
            for track_sign,word_sign in ((-1,-1),(-1,1),(1,-1),(1,1)):
                choice=next((c for c in ordered if not any(c[2][:4]) and
                             c[2][4]*track_sign>0 and c[2][5]*word_sign>0),None)
                if choice:
                    rescue.append(choice)
        else:
            # First-letter position is already proposed by the usual raster.
            # If it did not verify, remeasure the same positions after paint
            # settles rather than introducing a new motion or spacing search.
            for candidate in [c for c in ordered if c[2]==ZERO][:2]:
                rescue_finalists+=1
                answer=verify(candidate,settle=True)
                if answer:
                    verified.append(answer)
    for _,_,shape,x,y in rescue:
        candidates=[]
        for ox,oy in ((0,0),(0,-.5),(0,.5),(-.5,0),(.5,0)):
            dx,dy=x+ox,y+oy
            if max(abs(dx),abs(dy))>RADIUS:
                continue
            previews=[(v,v.candidate(shape,dx,dy)) for v in views.values()]
            if any(im is None for v,im in previews):
                continue
            try:
                loss=sum(Proxy(v,im).score(0,0) for v,im in previews)
            except ValueError:
                continue
            candidates.append((loss,abs(dx)+abs(dy),shape,dx,dy))
        for candidate in sorted(candidates,key=rank)[:2]:
            rescue_finalists+=1
            answer=verify(candidate,settle=True)
            if answer:
                verified.append(answer)
    verified.sort(key=final_rank)
    return verified,{"browser_shapes":len(seen),"browser_finalists":len(verified_cache),
                     "late_rescue_finalists":rescue_finalists,
                     "solid_ink_hypotheses":paint_trials,
                     "tested_font_ids":sorted({shape[0] for shape in seen if shape[0]}),
                     "rejected_font_or_shape":fallback_or_layout,
                     "font_fallback_rejections":sum(v.font_rejections for v in views.values()),
                     "invalid_layout_rejections":sum(v.layout_rejections for v in views.values()),
                     "ink_weight_rejections":sum(v.ink_rejections for v in views.values()),
                     "proof_rejections":{reason:sum(v.proof_rejections[reason] for v in views.values())
                                         for reason in next(iter(views.values())).proof_rejections},
                     "spacing_hypotheses_from_glyphs":len(anchors),
                     "tracking_tested":track_ok,"word_spacing_tested":words_ok,
                     "clipped_captures":sum(v.clipped_captures for v in views.values()),
                     "full_captures":sum(v.full_captures for v in views.values()),
                     "font_coverage_checks":sum(len(v.font_cache) for v in views.values()),
                     "first_verified_seconds":None if first is None else first["seconds"],
                     "search_seconds":round(perf_counter()-started,3)}

def search(base, proof, group, browser, renderer, progress):
    manifest=read_json(base/"manifest.json")
    nodes=expanded(manifest)
    by_scene={}
    for s,p in group.members:
        by_scene.setdefault(s,[]).append(p)
    affected=[(k,v) for k,v in proof["views"].items() if k.split("/",1)[0] in by_scene]
    require(len(affected)<=MAX_VIEWS and all(v["has_reference"] for _,v in affected),
            "Typography fitting supports at most eight fixed reference captures")
    with sync_playwright() as pw,pw.chromium.launch(executable_path=browser) as chromium,ExitStack() as stack:
        views={k:View(stack,chromium,base,v,k,by_scene[k.split("/",1)[0]],nodes,
                      renderer(manifest,base),group.allow_wrap) for k,v in affected}
        result,stats=optimize(views,group,progress)
        metrics={}
        for key,view in views.items():
            if key.endswith("/native"):
                for path,baseline in zip(view.paths,view.base["text"]):
                    metrics[view.scene,path]=baseline
    return result,stats,nodes,metrics


def apply(data, group, nodes, metrics, shape, dx, dy, inks):
    updated=deepcopy(data)
    for s,p in group.members:
        _,node,owner,definition=target(updated,s,p)
        fitted=variation(nodes[s,p],metrics[s,p],shape,dx,dy,inks.get((s,p)))
        for key in ("font","typography"):
            if fitted.get(key)==nodes[s,p].get(key):
                continue
            value=fitted.get(key)
            if owner is None:
                node[key]=value
                continue
            slots=definition.setdefault("slots",{})
            field=node.get(key)
            if isinstance(field,str) and field.startswith("$"):
                slot=field[1:]
            else:
                slot="type-"+key+"-"+hashlib.sha256(p.split("/",1)[1].encode()).hexdigest()[:10]
                require(slot not in slots,"Typography slot collision")
                slots[slot]=field
                node[key]="$"+slot
            owner.setdefault("slots",{})[slot]=value
    return updated


def verify_rebuild(previous, old_kit, candidate, new_kit, group, accepted, regions, browser, renderer):
    def structure(kit):
        m=read_json(kit/"manifest.json")
        m.pop("components",None)
        for key,n in expanded(m).items():
            for field in ("font","typography"):
                if key in group.members or n.get(field) is None:
                    n.pop(field,None)
        return m
    require(structure(old_kit)==structure(new_kit),"Typography changed undeclared layers, words or resources")
    recheck=[]
    for key,v in previous["views"].items():
        expected=accepted.get(key) or hash_rgb(read_rgb(old_kit/v["render"]))
        actual=hash_rgb(read_rgb(new_kit/candidate["views"][key]["render"]))
        if actual!=expected:
            require(key in accepted,f"Typography changed an unapproved capture: {key}")
            recheck.append(key)
        elif any((regions.get(key) or {}).get(name) for name in
                 ("requires_fresh_ink_check","requires_fresh_clipping_check")):
            recheck.append(key)
    if not recheck:
        return
    original,new=read_json(old_kit/"manifest.json"),read_json(new_kit/"manifest.json")
    old_nodes,new_nodes=expanded(original),expanded(new)
    with sync_playwright() as pw,pw.chromium.launch(executable_path=browser) as chromium,ExitStack() as stack:
        for key in recheck:
            scene=key.split("/",1)[0]
            paths=[p for s,p in group.members if s==scene]
            a=View(stack,chromium,old_kit,previous["views"][key],key,paths,old_nodes,
                   renderer(original,old_kit),group.allow_wrap)
            b=View(stack,chromium,new_kit,candidate["views"][key],key,paths,new_nodes,
                   renderer(new,new_kit),group.allow_wrap)
            nominal_ok=same_layout(a.base,b.base,group.allow_wrap)
            layout_ok=nominal_ok
            if not layout_ok and len(paths)==1:
                layout_ok=(same_layout(a.base,b.base,group.allow_wrap,range_guard=False)
                           and ink_inside(b.original,b.under,b.base,paths[0]))
            require(layout_ok,f"Typography rebuild changed geometry, wraps or painted bounds in {key}")
            clipping_ok,guarded=b.clipping_guard(b.original,required=not nominal_ok)
            require(clipping_ok,f"Typography rebuild clipped browser-painted ink in {key}")
            result=checked_region(a.reference,a.original,b.original,a.under,b.under)
            require(not weight_regresses(result),f"Rebuilt stroke weight regressed in {key}")
            if result is not None:
                result["verified_on_fresh_render"]=True
                if guarded:
                    result["unclipped_paint_verified"]=True
            regions[key]=result

def run_type_trial(spec,session,browser,*,renderer,**services):
    require(not session.exists() or not any(session.iterdir()),"Choose a new or empty typography session")
    data=read_json(spec)
    groups=definitions(data)
    state=run_trial(spec,session,browser,**services)
    result={"input":spec.name,"accepted_spec":spec.name if state["accepted"] else None,
            "decision":"unchanged" if state["accepted"] else "rejected","groups":[]}
    state["type_fit"]=result
    save_state(session,state)
    if not state["accepted"]:
        return state
    for group in groups:
        if not state["remaining"]:
            break
        base=session/state["accepted"]["kit"]
        previous=read_json(base/"proof.json")
        entry={"id":group.name,"decision":"unchanged"}
        result["groups"].append(entry)
        if all(v["changed_pixels"]==0 for k,v in previous["views"].items()
               if k.split("/",1)[0] in {s for s,p in group.members}):
            entry["reason"]="Already exact"
            continue
        def progress(candidate):
            entry["early_incumbent"]=candidate
            save_state(session,state)
        try:
            candidates,stats,nodes,metrics=search(base,previous,group,browser,renderer,progress)
        except ValueError as exc:
            entry["reason"]=str(exc)
            continue
        entry.update(stats)
        if not candidates:
            entry["reason"]="No safe typography gain in the bounded search"
            continue
        for _,_,shape,dx,dy,hashes,regions,inks in candidates[:2]:
            if not state["remaining"]:
                break
            updated=apply(data,group,nodes,metrics,shape,dx,dy,inks)
            font,size,leading,align,tracking,word=shape
            entry.update(face=font,weight=data["fonts"][font].get("weight",400) if font else None,
                         size_delta_px=size,leading_delta_px=leading,shift_px=[dx,dy],alignment=align,
                         tracking_delta_px=tracking,word_spacing_delta_px=word,
                         target_regions=regions,
                         fitted_ink=[{"scene":s,"layer":p,"color":c} for (s,p),c in sorted(inks.items())])
            with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",prefix="type-fit-",suffix=".json",
                                             dir=spec.parent,delete=False) as file:
                output=Path(file.name)
                json.dump(updated,file,ensure_ascii=False,indent=2)
                file.write("\n")
            keep=False
            try:
                state=run_trial(output,session,browser,**services,verify=lambda k,p:
                                verify_rebuild(previous,base,p,k,group,hashes,regions,browser,renderer))
                review=state["attempts"][-1]
                entry["decision"]=review["decision"]
                keep=entry["decision"]=="accepted"
                if keep:
                    data=updated
                    result.update(accepted_spec=output.name,decision="improved")
                    entry["unrelated_changed_pixels"]=0
                else:
                    entry["reason"]=review["reason"]
            finally:
                if not keep:
                    output.unlink(missing_ok=True)
            state["type_fit"]=result
            save_state(session,state)
            if keep:
                entry.pop("reason",None)
                break
    result["reason"]=("No typography groups declared" if not groups else
                      None if result["decision"]=="improved" else "No candidate met the typography gate")
    result["baseline"]={k:v["rgb_mae"] for k,v in state["attempts"][0]["reference_views"].items()}
    final=next(a for a in reversed(state["attempts"]) if a["kit"]==state["accepted"]["kit"])
    result["final"]={k:v["rgb_mae"] for k,v in final["reference_views"].items()}
    state["type_fit"]=result
    save_state(session,state)
    return state
