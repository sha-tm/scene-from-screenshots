"""Bounded browser typography trials. Text and layout are not rasterized."""
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import tempfile

from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

from geometry import collateral, error, magnitude, pixel_delta, read_rgb, scene_capture
from graphic_fit import path_ok, require, target
from trial import read_json, run_trial, save_state

MAX_GROUPS = 3
MAX_MEMBERS = 12
MAX_FONTS = 6
MAX_VIEWS = 8
MAX_SHAPES = 48
FINALISTS = 18
RADIUS = 8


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


JS_STATE = """paths => {
  const elements=[...document.querySelectorAll('[data-layer]')];
  const geometry=elements.map(n=>[n.dataset.layer,...['x','y','width','height'].map(k=>n.getBoundingClientRect()[k])]);
  const text=paths.map(path=>{
    const n=elements.find(n=>n.dataset.layer===path), c=getComputedStyle(n), r=n.getBoundingClientRect();
    const label=n.querySelector('[data-live-label]')||n;
    const range=document.createRange(); range.selectNodeContents(label);
    const rects=[...range.getClientRects()].filter(s=>s.width>0&&s.height>0);
    const lineCount=new Set(rects.map(k=>Math.round((k.top+k.bottom)/2))).size;
    const overflow=Math.max(0,...rects.flatMap(k=>[r.left-k.left,r.top-k.top,k.right-r.right,k.bottom-r.bottom]));
    return [label.textContent,parseFloat(c.fontSize),parseFloat(c.lineHeight)||null,lineCount,overflow];
  });
  return {geometry,text};
}"""


def variation(node, base, shape, dx=0, dy=0):
    font, size, leading, align = shape
    result=dict(node)
    config=dict(node.get("typography") or {})
    if font:
        result["font"]=font
    if size:
        config["size"]=round(base[1]+size,2)
    if leading:
        config["leading"]=round((base[2] or 1.2*base[1])+leading,2)
    if dx:
        config["x"]=config.get("x",0)+dx
    if dy:
        config["y"]=config.get("y",0)+dy
    if align:
        config["align"]=align
    if config or font:
        result["typography"]=config
    return result


class View:
    def __init__(self, stack, chromium, kit, proof, key, paths, nodes, renderer, wrap):
        self.key=key
        self.scene=key.split("/",1)[0]
        self.reference=read_rgb(kit/proof["reference"])
        self.original=read_rgb(kit/proof["render"])
        self.page,self.snap=stack.enter_context(
            scene_capture(chromium,kit,self.scene,self.reference))
        require(hash_rgb(self.snap())==hash_rgb(self.original),f"Unstable typography baseline: {key}")
        self.paths=paths
        self.nodes=[nodes[self.scene,p] for p in paths]
        require(all(n["kind"] in {"text","button"} for n in self.nodes),"Typography only accepts live text or buttons")
        self.base=self.page.evaluate(JS_STATE,paths)
        self.wrap=wrap
        self.font_rejections=0
        self.layout_rejections=0
        self.ink_rejections=0
        self.renderer=renderer
        self.original_markup=self.page.evaluate("""paths=>paths.map(p=>
            document.querySelector('[data-layer="'+p+'"]').outerHTML)""",paths)
        self.cdp=self.page.context.new_cdp_session(self.page)
        for domain in ("DOM","CSS"):
            self.cdp.send(domain+".enable")
        self.hide()
        self.under=self.snap()
        self.reset()
        delta=pixel_delta(self.original,self.reference)
        self.baseline_error=error(delta)
        self.baseline_changed=self.reference.width*self.reference.height-magnitude(delta).histogram()[0]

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
            if not used or not all(f["isCustomFont"] for f in used):
                return False
        return True

    def valid(self, *, template=False):
        state=self.page.evaluate(JS_STATE,self.paths)
        if state["geometry"]!=self.base["geometry"]:
            return False
        for was,now in zip(self.base["text"],state["text"]):
            if was[0]!=now[0] or not now[3] or (not self.wrap and now[3]!=was[3]):
                return False
            # A shape may overhang before its baseline offset is fitted.
            # Only fully verified candidates must meet the tight final box.
            if now[4]>max(2,was[4]+.01)+(RADIUS if template else 0):
                return False
        return True

    def candidate(self,shape,dx=0,dy=0,*,verify=False):
        markup=[]
        try:
            for path,node,metrics in zip(self.paths,self.nodes,self.base["text"]):
                changed=variation(node,metrics,shape,dx,dy)
                prefix=path.rpartition("/")[0]
                markup.append(self.renderer.render([changed],prefix))
        except ValueError:
            self.layout_rejections+=1
            return None
        try:
            self.write(markup)
            if shape[0]:
                self.page.evaluate("""async paths => {
                    await Promise.all(paths.map(p=>{
                        const n=document.querySelector('[data-layer="'+p+'"]'), c=getComputedStyle(n);
                        return document.fonts.load([c.fontStyle,c.fontWeight,c.fontSize,c.fontFamily].join(" "), n.textContent)
                            .catch(()=>[]);
                    }));
                    await document.fonts.ready;
                }""",self.paths)
            if not self.face_ok(shape[0]):
                self.font_rejections+=1
                return None
            if not self.valid(template=not verify):
                self.layout_rejections+=1
                return None
            after=self.snap()
            if not verify:
                return after
            delta=pixel_delta(after,self.reference)
            score=error(delta)
            count=self.reference.width*self.reference.height-magnitude(delta).histogram()[0]
            if score>self.baseline_error or count>self.baseline_changed:
                return None
            self.hide()
            hidden=self.snap()
            if collateral(self.original,after,self.under,hidden):
                return None
            box=ImageChops.lighter(magnitude(pixel_delta(self.original,self.under)),
                                   magnitude(pixel_delta(after,hidden))).getbbox()
            if box:
                l,t,r,b=box
                pixels=(r-l)*(b-t)*3
                region={"box":[l,t,r-l,b-t],
                        "before_rgb_mae":round(error(pixel_delta(self.original,self.reference).crop(box))/pixels,8),
                        "after_rgb_mae":round(error(delta.crop(box))/pixels,8)}
                ink=ink_coverage(self.reference,self.original,after,self.under,box)
                region["ink_weight"]=ink
                if ink["status"]=="verified" and ink["after_error_ratio"] > ink["before_error_ratio"]:
                    self.ink_rejections+=1
                    return None
            else:
                region=None
            return score-self.baseline_error,count-self.baseline_changed,hash_rgb(after),region
        finally:
            self.reset()


class Proxy:
    def __init__(self, view, image):
        paint=magnitude(pixel_delta(image,view.under))
        before=magnitude(pixel_delta(view.original,view.under)).getbbox()
        self.box=paint.getbbox()
        if not self.box or not before:
            raise ValueError("Typography template paints no attributable ink")
        left,top,right,bottom=self.box
        w,h=image.size
        self.roi=(max(0,min(left,before[0])-RADIUS),max(0,min(top,before[1])-RADIUS),
                  min(w,max(right,before[2])+RADIUS),min(h,max(bottom,before[3])+RADIUS))
        self.under=view.under.crop(self.roi)
        self.ref=view.reference.crop(self.roi)
        self.baseline=error(pixel_delta(view.original.crop(self.roi),self.ref))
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


def optimize(views, group):
    seen=set()
    ranking=[]
    fallback_or_layout=0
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
            if shape!=(None,0,0,None) or dx or dy:
                ranking.append((gain, distance+abs(shape[1])+abs(shape[2]), shape,dx,dy))

    for face in (None,*group.fonts):
        for size in (0,-3,3,-1,1):
            probe((face,size,0,None))
    best=list(dict.fromkeys(x[2] for x in sorted(ranking,key=lambda x:(x[0],x[1],str(x[2]),x[3:]))))[:8]
    for ds,dl in ((0,-2),(0,2),(-1,-2),(1,2),(-1,0),(1,0)):
        for face,size,leading,align in best:
            probe((face,size+ds,leading+dl,align))
        if (ds,dl)==(0,-2):
            for face,size,leading,align in best[:3]:
                for candidate_alignment in group.alignments:
                    probe((face,size,leading,candidate_alignment))
    ordered=sorted(ranking,key=lambda x:(x[0],x[1],str(x[2]),x[3:]))
    per_face={}
    for candidate in ordered:
        per_face.setdefault(candidate[2][0],candidate)
    # A shift-only favorite must not consume every real-render slot before
    # alternate physical weights have actually been compared.
    anchors=[x for x in ordered if x[2]==(None,0,0,None)][:3]
    primary=ordered[:FINALISTS-len(per_face)-len(anchors)]
    finalists=list(dict.fromkeys(primary+anchors+list(per_face.values())+ordered))[:FINALISTS]
    verified=[]
    for _,_,shape,dx,dy in finalists:
        values={}
        for key,view in views.items():
            score=view.candidate(shape,dx,dy,verify=True)
            if score is None:
                break
            values[key]=score
        if len(values)==len(views) and sum(x[0] for x in values.values())<0:
            verified.append((sum(x[0] for x in values.values()),sum(x[1] for x in values.values()),
                             shape,dx,dy,{key:x[2] for key,x in values.items()},
                             {key:x[3] for key,x in values.items()}))
    verified.sort(key=lambda x:(x[0],x[1],abs(x[2][1])+abs(x[2][2])+abs(x[3])+abs(x[4]),
                                x[2][0] is not None,str(x[2]),x[3:5]))
    return verified,{"browser_shapes":len(seen),"browser_finalists":len(finalists),
                     "tested_font_ids":sorted({shape[0] for shape in seen if shape[0]}),
                     "rejected_font_or_shape":fallback_or_layout,
                     "font_fallback_rejections":sum(v.font_rejections for v in views.values()),
                     "invalid_layout_rejections":sum(v.layout_rejections for v in views.values()),
                     "ink_weight_rejections":sum(v.ink_rejections for v in views.values())}


def search(base, proof, group, browser, renderer):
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
        result,stats=optimize(views,group)
        metrics={}
        for key,view in views.items():
            if key.endswith("/native"):
                for path,baseline in zip(view.paths,view.base["text"]):
                    metrics[view.scene,path]=baseline
    return result,stats,nodes,metrics


def apply(data, group, nodes, metrics, shape, dx, dy):
    updated=deepcopy(data)
    for s,p in group.members:
        _,node,owner,definition=target(updated,s,p)
        fitted=variation(nodes[s,p],metrics[s,p],shape,dx,dy)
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


def verify_rebuild(previous, old_kit, candidate, new_kit, group, accepted):
    def structure(kit):
        m=read_json(kit/"manifest.json")
        m.pop("components",None)
        for key,n in expanded(m).items():
            for field in ("font","typography"):
                if key in group.members or n.get(field) is None:
                    n.pop(field,None)
        return m
    require(structure(old_kit)==structure(new_kit),"Typography changed undeclared layers, words or resources")
    for key,v in previous["views"].items():
        expected=accepted.get(key) or hash_rgb(read_rgb(old_kit/v["render"]))
        actual=hash_rgb(read_rgb(new_kit/candidate["views"][key]["render"]))
        require(actual==expected,f"Typography rebuild differs from verified pixels: {key}")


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
        try:
            candidates,stats,nodes,metrics=search(base,previous,group,browser,renderer)
        except ValueError as exc:
            entry["reason"]=str(exc)
            continue
        entry.update(stats)
        if not candidates:
            entry["reason"]="No safe typography gain in the bounded search"
            continue
        _,_,shape,dx,dy,hashes,regions=candidates[0]
        updated=apply(data,group,nodes,metrics,shape,dx,dy)
        font,size,leading,align=shape
        entry.update(face=font,weight=data["fonts"][font].get("weight",400) if font else None,
                     size_delta_px=size,leading_delta_px=leading,shift_px=[dx,dy],alignment=align,
                     target_regions=regions)
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",prefix="type-fit-",suffix=".json",
                                         dir=spec.parent,delete=False) as file:
            output=Path(file.name)
            json.dump(updated,file,ensure_ascii=False,indent=2)
            file.write("\n")
        keep=False
        try:
            state=run_trial(output,session,browser,**services,verify=lambda k,p:
                            verify_rebuild(previous,base,p,k,group,hashes))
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
    result["reason"]=("No typography groups declared" if not groups else
                      None if result["decision"]=="improved" else "No candidate met the typography gate")
    result["baseline"]={k:v["rgb_mae"] for k,v in state["attempts"][0]["reference_views"].items()}
    final=next(a for a in reversed(state["attempts"]) if a["kit"]==state["accepted"]["kit"])
    result["final"]={k:v["rgb_mae"] for k,v in final["reference_views"].items()}
    state["type_fit"]=result
    save_state(session,state)
    return state
