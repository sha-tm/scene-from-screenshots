"""Conservatively recover small graphics near live text from fixed screenshots."""
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import median
import tempfile
from unicodedata import category

from PIL import Image, ImageChops, ImageDraw, ImageFilter
from playwright.sync_api import Error as BrowserError, sync_playwright

from geometry import error, magnitude, pixel_delta, read_rgb, scene_capture
from trial import read_json, run_trial, save_state

MAX_GRAPHIC = 48
MIN_GRAPHIC = 6
MAX_LABELS = 36
MAX_SCENES = 4
ID = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def path_ok(path):
    return isinstance(path, str) and all(ID.fullmatch(x) for x in path.split("/"))


def hints_for(data):
    hints = data.get("graphic_hints", [])
    require(isinstance(hints, list) and len(hints) <= MAX_LABELS, "Too many graphic hints")
    result = {}
    scenes = {x["id"] for x in data["scenes"] if x.get("reference") and x.get("layout", "fixed") == "fixed"}
    for hint in hints:
        scene, path = hint["scene"], hint["layer"]
        require(scene in scenes and path_ok(path), "Graphic hint needs a valid reference-backed fixed layer")
        require(hint.get("side") in {None, "left", "right"}, "Graphic hint side must be left or right")
        for key in ("placeholder", "text", "alt", "asset"):
            require(key not in hint or isinstance(hint[key], str), f"Invalid graphic hint {key}")
        if "placeholder" in hint:
            require(len(hint["placeholder"]) == 1 and not hint["placeholder"].isalnum() and
                    not hint["placeholder"].isspace(),
                    "Graphic placeholder must be one non-alphanumeric symbol")
        if "asset" in hint:
            require(ID.fullmatch(hint["asset"]), "Invalid graphic asset ID")
        box = hint.get("region")
        require(box is None or (isinstance(box, list) and len(box) == 4 and
                all(type(x) is int and x >= 0 for x in box) and
                all(MIN_GRAPHIC <= x <= 2*MAX_GRAPHIC for x in box[2:])),
                "Graphic region must be a small native [x,y,w,h] box")
        require((scene,path) not in result, "Duplicate graphic hint")
        result[scene,path] = hint
    return result


def target(data, scene_id, path):
    scene = next(x for x in data["scenes"] if x["id"] == scene_id)
    nodes, owner, definition = scene["nodes"], None, None
    for part in path.split("/"):
        matches = [x for x in nodes if x["id"] == part]
        require(len(matches) == 1, f"Layer is not directly authored: {path}")
        node = matches[0]
        if "component" in node:
            require(owner is None, "Nested component definitions require an explicit graphic slot")
            definition = data["components"][node["component"]]
            owner, nodes = node, definition["nodes"]
        else:
            nodes = node.get("children", [])
    return scene, node, owner, definition


def marker(text, hint):
    if not text.strip():
        return None
    marks=hint.get("placeholder") or "".join(sorted({c for c in text if category(c) in {"So","Sm"}}))
    if not marks:
        return None
    left = re.match(r"^\s*(["+re.escape(marks)+r"])(?:\s+|$)", text)
    right = re.search(r"(?:\s+|^)(["+re.escape(marks)+r"])\s*$", text)
    runs = [("left",left),("right",right)]
    for side, match in runs:
        if not match or hint.get("side") not in {None,side}:
            continue
        start,end = match.span()
        keep = (text[end:] if side == "left" else text[:start]).strip()
        require(hint.get("text",keep) == keep, "Graphic hint would change live label words")
        if keep or hint.get("alt", "").strip():
            return side, start, end, keep
    return None


JS_LABELS = """() => [...document.querySelectorAll('[data-kind="text"],[data-kind="button"]')]
  .filter(n => n.getBoundingClientRect().width > 0 && !n.hasAttribute('data-graphic-space'))
  .map(n => [n.dataset.layer, n.dataset.kind, n.dataset.role, n.textContent])"""
JS_RECTS = """([path,start,end]) => {
  const node=document.querySelector('[data-layer="'+path+'"]');
  const text=(node.querySelector('[data-live-label]')||node).firstChild;
  if (!text || text.nodeType!==3) return null;
  const rect=(a,b) => {
    const r=document.createRange(); r.setStart(text,a); r.setEnd(text,b);
    const all=r.getClientRects(); if (all.length!==1) return null;
    const k=all[0]; return [k.left,k.top,k.right,k.bottom];
  };
  const z=node.getBoundingClientRect();
  return [rect(0,text.length), start===end?null:rect(start,end),
    start===end?rect(0,text.length):rect(start===0?end:0,start===0?text.length:start),
    [z.left,z.top,z.right,z.bottom]];
}"""


def bounds(rect):
    return math.floor(rect[0]),math.floor(rect[1]),math.ceil(rect[2]),math.ceil(rect[3])


def clip(box, width, height):
    return max(0,box[0]),max(0,box[1]),min(width,box[2]),min(height,box[3])


def touching(a,b,padding=0):
    return a[0] < b[2]+padding and a[2] > b[0]-padding and a[1] < b[3]+padding and a[3] > b[1]-padding


def components(matrix):
    left = set(matrix)
    groups = []
    for seed in sorted(left):
        if seed not in left:
            continue
        current = [seed]
        left.remove(seed)
        for x,y in current:
            for dx,dy in ((-1,-1),(-1,0),(-1,1),(0,-1),(0,1),(1,-1),(1,0),(1,1)):
                p=x+dx,y+dy
                if p in left:
                    left.remove(p)
                    current.append(p)
        groups.append(current)
    return sorted(groups,key=lambda g:(-len(g),min(g)))


def spread(a,b):
    return max(abs(x-y) for x,y in zip(a,b))


def box_of(points, margin=0):
    xs,ys=zip(*points)
    return min(xs)-margin,min(ys)-margin,max(xs)+1+margin,max(ys)+1+margin


def backdrop(reference, under, box):
    left, top, right, bottom = box
    if left < 2 or right+2 > reference.width or top < 2 or bottom+2 > reference.height:
        return None
    rows = []
    for y in range(top,bottom):
        a = [reference.getpixel((x,y)) for x in (left-2,left-1)]
        b = [reference.getpixel((x,y)) for x in (right,right+1)]
        c = [tuple(round(median(p[i] for p in group)) for i in range(3)) for group in (a,b)]
        if (spread(*c) > 18 or spread(*a) > 10 or spread(*b) > 10 or
                spread(c[0],under.getpixel((left-1,y))) > 22 or
                spread(c[1],under.getpixel((right,y))) > 22 or
                (rows and max(spread(p,q) for p,q in zip(rows[-1],c)) > 12)):
            return None
        rows.append(c)
    return rows


def matte(reference, under, probe, protected):
    # Browser paint is a seed, not the source of the asset’s colors.
    raw = magnitude(pixel_delta(reference.crop(probe),under.crop(probe)))
    points = {(x+probe[0],y+probe[1]) for y in range(raw.height) for x in range(raw.width)
              if raw.getpixel((x,y)) >= 30}
    groups = components(points)
    if not groups:
        return None,"No distinct residual"
    core = groups[0]
    seed = box_of(core)
    outsiders = [g for g in groups[1:] if not all(seed[0] <= x < seed[2] and seed[1] <= y < seed[3]
                                                for x,y in g)]
    if len(core) < 14 or (outsiders and len(outsiders[0]) >= max(12,len(core)*.35)):
        return None,"Residual is split or text-like"
    w,h=seed[2]-seed[0],seed[3]-seed[1]
    if not (MIN_GRAPHIC <= min(w,h) <= max(w,h) <= MAX_GRAPHIC and .5 <= w/h <= 2
            and .08 <= len(core)/(w*h) <= .88):
        return None,"Residual is not a compact isolated graphic"
    if touching(seed,protected):
        return None,"Graphic would touch retained live text"
    for margin in range(2,7):
        box=box_of(core,margin)
        rows=backdrop(reference,under,box)
        if rows is None:
            continue
        left,top,right,bottom=box
        pixels={}
        for y,(a,b) in enumerate(rows):
            for x in range(right-left):
                ratio=(x+1)/(right-left+1)
                bg=tuple(round(av+(bv-av)*ratio) for av,bv in zip(a,b))
                px=reference.getpixel((left+x,top+y))
                pixels[x,y]=(px,bg,spread(px,bg))
        # Recover small internal islands while excluding unrelated JPEG noise.
        fine=components([p for p,(_,_,v) in pixels.items() if v>=8])
        seed_pixels={(x-left,y-top) for x,y in core}
        fine=[g for g in fine if seed_pixels.intersection(g) or
              (len(g)>=3 and all(seed[0]<=x+left<seed[2] and seed[1]<=y+top<seed[3] for x,y in g))]
        if not fine:
            continue
        mask=set().union(*map(set,fine))
        image=Image.new("RGBA",(right-left,bottom-top))
        if not any(x in (0,image.width-1) or y in (0,image.height-1) for x,y in mask):
            break
    else:
        return None,"Uncertain backdrop, clipping or unclosed matte edge"
    for x,y in mask:
        px,bg,delta=pixels[x,y]
        peak=max(pixels.get((x+dx,y+dy),(None,None,0))[2]
                 for dx in range(-2,3) for dy in range(-2,3))
        physical=max((o-b)/max(1,255-b) if o>=b else (b-o)/max(1,b) for o,b in zip(px,bg))
        alpha=min(1,max(physical, min(1,delta/max(1,.93*peak))))
        rgb=tuple(max(0,min(255,round(b+(o-b)/alpha))) for o,b in zip(px,bg))
        image.putpixel((x,y),(*rgb,round(255*alpha)))
    if image.getchannel("A").getextrema()[0] != 0:
        return None,"Extraction lacks transparent pixels"
    return (box,image,len(core)),None


@dataclass
class Proposal:
    scene: str
    path: str
    role: str
    side: str
    box: tuple
    image: Image.Image
    strength: int
    original: str
    retained: str | None
    width: float
    glyph: tuple | None
    ink: tuple | None
    shift: int
    asset: str | None
    alt: str
    residual: tuple | None = None


def probe_for(hint,edge,all_rect,icon,keep,owner,size):
    if "region" in hint:
        x,y,w,h=hint["region"]
        return clip((x,y,x+w,y+h),*size)
    r=icon if icon else all_rect
    cy=(r[1]+r[3])/2
    if icon:
        cx=(icon[0]+icon[2])/2
        l,h=math.floor(cx-33),math.ceil(cx+33)
        if keep:
            if edge=="left":
                h=min(h,math.floor(keep[0])+4)
                l=max(h-84,min(l,math.floor(owner[0])+2))
            else:
                l=max(l,math.ceil(keep[2])-4)
                h=min(l+84,max(h,math.ceil(owner[2])-2))
    elif edge=="left":
        l,h=math.floor(r[0])-54,math.floor(r[0])-3
    else:
        l,h=math.ceil(r[2])+3,math.ceil(r[2])+54
    return clip((l,math.floor(cy-26),h,math.ceil(cy+26)),*size)


def label_shift(reference, before, under, retained, graphic_box, edge):
    """Align the nearest live ink edge to a separate screenshot ink run."""
    retained=clip(retained,*reference.size)
    old=magnitude(pixel_delta(before.crop(retained),under.crop(retained))).point(
        lambda p:255 if p>=16 else 0)
    old_box=old.getbbox()
    if old_box is None:
        return None,0
    direction=1 if edge=="left" else -1
    x_old=retained[0]+old_box[0 if direction==1 else 2]-(direction==-1)
    inner=graphic_box[2]+2 if direction==1 else graphic_box[0]-3
    x_max=x_old+direction*24
    for x in range(inner,x_max,direction):
        if not 0 <= x < reference.width:
            break
        if sum(spread(reference.getpixel((x,y)),under.getpixel((x,y)))>=40
               for y in range(retained[1],retained[3])) >= 3:
            delta=x-x_old
            return (retained,old), delta if abs(delta)<=24 else 0
    return (retained,old),0


def locate(data,kit,proof,browser,hints):
    from residual_art import intent_windows,scan
    windows=intent_windows(data,require,path_ok)
    found, ignored, residual_report = [], [], []
    scenes=[s for s in data["scenes"] if s.get("reference") and s.get("layout","fixed")=="fixed"]
    require(len(scenes)<=MAX_SCENES,f"Graphic fit supports at most {MAX_SCENES} fixed scenes")
    with sync_playwright() as pw,pw.chromium.launch(executable_path=browser) as chromium:
        for scene in scenes:
            scene_id=scene["id"]
            view=proof["views"][scene_id+"/native"]
            reference=read_rgb(kit/view["reference"])
            before=read_rgb(kit/view["render"])
            with scene_capture(chromium,kit,scene_id,reference) as (page,snap):
                require(pixel_delta(before,snap()).getbbox() is None,"Unstable graphic fit baseline")
                labels=page.evaluate(JS_LABELS)
                # Record all live ranges, even when only some are searched.
                all_ink={}
                for path,kind,role,text in labels:
                    rects=page.evaluate(JS_RECTS,[path,0,0])
                    if rects and rects[0]:
                        all_ink[path]=bounds(rects[0])
                for path,kind,role,text in labels[:MAX_LABELS]:
                    hint=hints.get((scene_id,path),{})
                    hit=marker(text,hint)
                    if path not in all_ink or ("placeholder" in hint and not hit):
                        ignored.append({"scene":scene_id,"layer":path,"reason":"No safe live-label boundary"})
                        continue
                    if hit and not hit[3] and kind=="button":
                        ignored.append({"scene":scene_id,"layer":path,"reason":"Preserve icon-only button name"})
                        continue
                    if hit:
                        try:
                            _, authored, owner, _=target(data,scene_id,path)
                            require(owner is None or authored["text"].startswith("$"),
                                    "Component label is not independently bound")
                        except ValueError as exc:
                            ignored.append({"scene":scene_id,"layer":path,"reason":str(exc)})
                            continue
                        side,a,b,keep=hit
                    else:
                        side,a,b,keep=hint.get("side"),0,0,None
                    utf16=lambda index: len(text[:index].encode("utf-16-le"))//2
                    rects=page.evaluate(JS_RECTS,[path,utf16(a),utf16(b)])
                    if not rects or (hit and (not rects[1] or (keep and not rects[2]))):
                        continue
                    all_rect,graphic_rect,retained_rect,owner_rect=rects
                    protected=bounds(retained_rect) if retained_rect and (not hit or keep) else (0,0,0,0)
                    under=before
                    glyph=bounds(graphic_rect) if graphic_rect else None
                    if glyph:
                        node=page.locator(f'[data-layer="{path}"]')
                        css=node.evaluate("n => n.getAttribute('style')")
                        node.evaluate("n => n.style.setProperty('color','transparent','important')")
                        under=snap()
                        node.evaluate("(n,css) => n.setAttribute('style',css)",css)
                    for edge in (side,) if side else ("left","right"):
                        probe=probe_for(hint,edge,all_rect,graphic_rect,retained_rect,owner_rect,reference.size)
                        if probe[2]-probe[0] < MIN_GRAPHIC or probe[3]-probe[1] < MIN_GRAPHIC:
                            continue
                        boundary=protected
                        if hit and keep and retained_rect:
                            x,y,r,b=protected
                            boundary=(x+4,y,r,b) if edge=="left" else (x,y,r-4,b)
                        proposal,reason=matte(reference,under,probe,boundary)
                        if proposal:
                            box,rgba,strength=proposal
                            if any(touching(box,r,1) for k,r in all_ink.items() if k!=path):
                                proposal=None; reason="Would touch a neighboring live label"
                        if proposal:
                            width=round(graphic_rect[2]-graphic_rect[0],4) if graphic_rect else 0
                            ink,shift=label_shift(reference,before,under,protected,box,edge) if hit and keep else (None,0)
                            found.append(Proposal(scene_id,path,role,edge,box,rgba,strength,text,keep,width,
                                                  glyph,ink,shift,hint.get("asset"),hint.get("alt","") if not keep else ""))
                        elif hit or hint:
                            ignored.append({"scene":scene_id,"layer":path,"side":edge,"reason":reason})
                candidates,trace=scan(reference,before,page,windows.get(scene_id,()),
                                      components=components,box_of=box_of,bounds=bounds,
                                      touching=touching,matte=matte,minimum=MIN_GRAPHIC,maximum=MAX_GRAPHIC)
                residual_report.extend({"scene":scene_id,**r} for r in trace)
                for box,image,gain,digest,region,intent,old,new,probe in candidates:
                    found.append(Proposal(scene_id,region,"decoration","residual",box,image,gain,
                                          "",None,0,None,None,0,"residual-art-"+digest,"",
                                          (region,intent,old,new,probe)))
    return found,ignored,residual_report


def persist(data, proposals, source_dir, *, shared_matte=False):
    result=deepcopy(data)
    assets=result.setdefault("assets",{})
    paths=[]
    records=[]
    try:
        for p in proposals:
            if p.residual:
                scene=next(s for s in result["scenes"] if s["id"]==p.scene)
                role=p.role
            else:
                scene, raw, owner, definition=target(result,p.scene,p.path)
                root=next(n for n in scene["nodes"] if n["id"]==p.path.split("/")[0])
                role="ui" if "ui" in (p.role,root.get("role")) else p.role
            if p.retained is not None:
                visual={"side":p.side,"width":p.width,"shift":p.shift} if p.retained else None
                if owner is None:
                    raw.update(text=p.retained,visual_space=visual)
                else:
                    label=raw["text"][1:]
                    slot="graphic-space-"+hashlib.sha256(p.path.split("/",1)[1].encode()).hexdigest()[:10]
                    definitions=definition.setdefault("slots",{})
                    require(slot not in definitions or raw.get("visual_space")=="$"+slot,
                            "Graphic spacer slot collision")
                    definitions[slot]=None
                    raw["visual_space"]="$"+slot
                    owner.setdefault("slots",{}).update({label:p.retained,slot:visual})
            digest=hashlib.sha256(str(p.image.size).encode()+p.image.tobytes()).hexdigest()[:12]
            anchor=p.path+"/"+p.side
            if p.residual:
                anchor+="/"+"/".join(map(str,p.box))
            slot_key=hashlib.sha256(anchor.encode()).hexdigest()[:12]
            name=p.asset or "recovered-graphic-"+slot_key
            require(name not in assets or assets[name].get("notes")=="Isolated screenshot graphic; edge alpha inferred.",
                    "Graphic asset ID conflicts with existing resource")
            group=assets.setdefault(name,{"role":"art" if p.residual else "icon",
                                          "notes":"Isolated screenshot graphic; edge alpha inferred.",
                                          "variants":{}})
            variant="matte-"+digest
            if variant not in group["variants"]:
                with tempfile.NamedTemporaryFile(prefix="fit-graphic-",suffix=".png",dir=source_dir,delete=False) as f:
                    paths.append(Path(f.name))
                    p.image.save(f,format="PNG")
                group["variants"][variant]={"file":paths[-1].name}
            x,y,r,b=p.box
            node_id="graphic-"+slot_key
            require(not any(n["id"]==node_id for n in scene["nodes"]),"Graphic layer already exists")
            scene["nodes"].append({"id":node_id,"kind":"art","asset":name,"variant":variant,
                                  "role":role,"class":"graphic-overlay","alt":p.alt,"box":[x,y,r-x,b-y]})
            receipt={"scene":p.scene,"layer":p.path,"created_layer":node_id,"side":p.side,"box":[x,y,r-x,b-y],
                     "asset":name,"variant":variant,"live_text_preserved":p.retained is None or bool(p.retained),
                     "label_shift_px":p.shift}
            if p.residual:
                window,intent,old,new,_=p.residual
                receipt.update(region=window,intent=intent,alpha="inferred")
                if shared_matte:
                    receipt["shared_model"]="two-background calibrated matte"
                else:
                    receipt["crop_proxy_rgb_sum"]=[old,new]
            records.append(receipt)
    except Exception:
        for path in paths:
            path.unlink(missing_ok=True)
        raise
    return result,paths,records


def pixel_gate(before,old_kit,after,new_kit,proposals):
    for key,view in before["views"].items():
        scene=key.split("/",1)[0]
        original=read_rgb(old_kit/view["render"])
        final=read_rgb(new_kit/after["views"][key]["render"])
        changed=magnitude(pixel_delta(original,final))
        allowed=Image.new("L",original.size)
        for p in proposals:
            if p.scene!=scene:
                continue
            mask=p.image.getchannel("A").point(lambda x:255 if x else 0)
            bounds=(p.box[0],p.box[1])
            layer=Image.new("L",original.size)
            layer.paste(mask,bounds)
            allowed=ImageChops.lighter(allowed,layer)
            draw=ImageDraw.Draw(allowed)
            if p.glyph:
                x,y,r,b=p.glyph
                draw.rectangle((x,y,r-1,b-1),fill=255)
            if p.ink and p.shift:
                rect,ink=p.ink
                for dx in (0,p.shift):
                    layer=Image.new("L",original.size)
                    layer.paste(ink,(rect[0]+dx,rect[1]))
                    allowed=ImageChops.lighter(allowed,layer.filter(ImageFilter.MaxFilter(3)))
        require(not ImageChops.multiply(changed,ImageChops.invert(allowed)).getbbox(),
                f"Graphic changed retained text or unrelated pixels in {key}")


def residual_proof(session,baseline,previous,accepted,latest,group,records):
    """Review transfer mattes as inferences, not ground-truth hidden paint."""
    for p,receipt in zip(group,records):
        if not p.residual:
            continue
        key=p.scene+"/native"
        before=read_rgb(baseline/previous["views"][key]["render"]).crop(p.box)
        after=read_rgb(accepted/latest["views"][key]["render"]).crop(p.box)
        target=read_rgb(accepted/latest["views"][key]["reference"]).crop(p.box)
        delta=pixel_delta(target,after)
        panels=[target,before,after,delta.point(lambda x:min(255,4*x))]
        for color in ("black","white"):
            panels.append(Image.alpha_composite(Image.new("RGBA",p.image.size,color),p.image).convert("RGB"))
        names=("Reference","Before","After","Diff x4","Black","White")
        w,h=p.image.size
        width=max(98,2*w+8)
        height=2*h+25
        sheet=Image.new("RGB",(width*3,height*2),"#28303a")
        draw=ImageDraw.Draw(sheet)
        for i,(name,im) in enumerate(zip(names,panels)):
            x,y=i%3*width,i//3*height
            draw.text((x+4,y+3),name,fill="white")
            sheet.paste(im.resize((2*w,2*h),Image.Resampling.NEAREST),(x+4,y+20))
        output=session/"graphics-proof"/(p.scene+"-"+receipt["created_layer"]+".png")
        output.parent.mkdir(exist_ok=True)
        sheet.save(output)
        raw_before=pixel_delta(target,before)
        receipt["native_crop"]={"before_rgb_mae":round(error(raw_before)/(3*w*h),8),
                                "after_rgb_mae":round(error(delta)/(3*w*h),8),
                                "before_changed_pixels":w*h-magnitude(raw_before).histogram()[0],
                                "after_changed_pixels":w*h-magnitude(delta).histogram()[0]}
        receipt["transparent_review"]=str(output.relative_to(session))

def run_graphic_trial(spec,session,browser,**services):
    require(not session.exists() or not any(session.iterdir()),"Choose a new or empty session directory")
    data=read_json(spec)
    hints=hints_for(data)
    state=run_trial(spec,session,browser,**services)
    result={"input":spec.name,"accepted_spec":spec.name if state["accepted"] else None,
            "decision":"unchanged" if state["accepted"] else "rejected","trials":[]}
    state["graphic_fit"]=result
    save_state(session,state)
    if not state["accepted"]:
        return state
    base=session/state["accepted"]["kit"]
    proof=read_json(base/"proof.json")
    proposals,ignored,residual_report=locate(data,base,proof,browser,hints)
    result["unresolved"]=ignored[:MAX_LABELS]
    result["proposals"]=len(proposals)
    result["residual_discovery"]=residual_report
    groups=defaultdict(list)
    for p in proposals:
        key=("residual",p.asset) if p.residual else (p.path,p.side)
        groups[key].append(p)
    ordered=sorted(groups.values(),key=lambda g:(g[0].residual is not None,
        -sum(x.glyph is not None for x in g),-sum(x.strength for x in g),g[0].path,g[0].box))
    from shared_residual import propose,visible_score
    diagnostics={"decision":"abstain","reason":"No eligible independently verified pair"}
    result["sharing"]=diagnostics
    shared=None
    try:
        shared=propose(base,proof,browser,proposals,diagnostics)
    except (BrowserError,OSError,ValueError):
        diagnostics["reason"]="Native shared comparison unavailable"
    originals=()
    linked=[]
    if shared:
        linked,originals,qualification=shared
        start=next(i for i,group in enumerate(ordered) if group[0].residual)
        ordered.insert(start,list(originals))
        diagnostics.update(qualification)
        diagnostics["reason"]="Pair has not yet been independently verified"
    accepted_pair=None
    standalone_entry=None
    for group in ordered:
        if not state["remaining"]:
            break
        if accepted_pair and any(any(p is old for old in originals) for p in group) and group is not linked:
            continue
        pairing=group is linked
        pair_standalone=len(group)==2 and len(originals)==2 and all(p is old for p,old in zip(group,originals))
        base=session/state["accepted"]["kit"]
        proof=read_json(base/"proof.json")
        entry={"label":group[0].path,"decision":"unchanged"}
        result["trials"].append(entry)
        files=[]
        keep=False
        try:
            draft=data
            if pairing:
                draft=deepcopy(data)
                for record in accepted_pair:
                    scene=next(scene for scene in draft["scenes"] if scene["id"]==record["scene"])
                    scene["nodes"]=[node for node in scene["nodes"] if node["id"]!=record["created_layer"]]
                    draft["assets"].pop(record["asset"])
            updated,files,records=persist(draft,group,spec.parent,shared_matte=pairing)
            with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",prefix="graphic-fit-",suffix=".json",
                                             dir=spec.parent,delete=False) as f:
                files.append(Path(f.name))
                json.dump(updated,f,ensure_ascii=False,indent=2)
                f.write("\n")
            def verify(kit,fitted):
                pixel_gate(proof,base,fitted,kit,[*group,*originals] if pairing else group)
                if pairing:
                    for candidate,original in zip(group,originals):
                        key=original.scene+"/native"
                        patch=tuple((min if i<2 else max)(u,v) for i,(u,v) in enumerate(
                            zip(candidate.box,original.box)))
                        target=read_rgb(kit/fitted["views"][key]["reference"]).crop(patch)
                        score=visible_score(target,read_rgb(kit/fitted["views"][key]["render"]).crop(patch))
                        solo=visible_score(target,read_rgb(base/proof["views"][key]["render"]).crop(patch))
                        diagnostics.setdefault("placements",[]).append({
                            "scene":original.scene,"standalone_rgb_sum_and_pixels":solo,
                            "shared_rgb_sum_and_pixels":score})
                        require(all(new<=old for new,old in zip(score,solo)),
                                "Shared matte regressed a standalone Chromium placement")
            def evidence(kit,fitted):
                residual_proof(kit.parent,base,proof,kit,fitted,group,records)
                for record in records:
                    if "transparent_review" in record:
                        record["transparent_review"]=str(kit.parent.relative_to(session)/record["transparent_review"])
            state=run_trial(files[-1],session,browser,**services,verify=verify,after_preview=evidence,
                            allow_equal=pairing)
            review=state["attempts"][-1]
            entry.update(decision=review["decision"],graphics=records)
            keep=review["decision"]=="accepted"
            if keep:
                data=updated
                result.update(accepted_spec=files[-1].name,decision="improved")
                entry["unrelated_changed_pixels"]=0
                if pair_standalone:
                    accepted_pair=records
                    standalone_entry=entry
                    if state["remaining"]:
                        ordered.insert(ordered.index(group)+1,linked)
                        diagnostics.update(decision="proposed",reason="Native comparison pending")
                    else:
                        diagnostics.update(reason="Trial budget reserved for standalone art")
                if pairing:
                    standalone_entry["decision"]="superseded"
                    diagnostics.pop("reason",None)
                    diagnostics["decision"]="accepted"
            else:
                entry["reason"]=review["reason"]
                if pairing:
                    result["sharing"].update(decision="rejected",reason=review["reason"])
        except ValueError as exc:
            entry["reason"]=str(exc)
            if pairing:
                result["sharing"].update(decision="rejected",reason=str(exc))
        finally:
            if not keep:
                for file in files:
                    file.unlink(missing_ok=True)
        state["graphic_fit"]=result
        save_state(session,state)
    result["baseline"]={k:v["rgb_mae"] for k,v in state["attempts"][0]["reference_views"].items()}
    final=next(a for a in reversed(state["attempts"]) if a["kit"]==state["accepted"]["kit"])
    result["final"]={k:v["rgb_mae"] for k,v in final["reference_views"].items()}
    state["graphic_fit"]=result
    save_state(session,state)
    return state
