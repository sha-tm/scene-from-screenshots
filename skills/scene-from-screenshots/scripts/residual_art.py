"""Conservative, screenshot-only proposals inside known decorative intent."""
from collections import Counter
import hashlib
from statistics import median

from PIL import Image

from geometry import error, magnitude, pixel_delta

MAX_WINDOWS=8
MAX_WINDOW_PIXELS=88_000
MAX_PROPOSALS=24
EDGE=5

JS_WINDOWS="""() => {
  const box=n=>{const r=n.getBoundingClientRect();return [r.left,r.top,r.right,r.bottom]};
  const seen=n=>n.getBoundingClientRect().width>0&&n.getBoundingClientRect().height>0;
  const surfaces=[...document.querySelectorAll('[data-kind="group"][data-role="decoration"]')]
    .filter(seen).map(n=>[n.dataset.layer,box(n)]);
  const blocked=[...document.querySelectorAll('[data-kind="text"],[data-kind="button"],[data-kind="art"],[data-kind="slice"]')]
    .filter(seen).filter(n=>!(n.dataset.kind==='art'&&['background','backdrop','scenery'].includes(n.dataset.role)))
    .flatMap(n=>{
      const boxes=[box(n)];
      if(['text','button'].includes(n.dataset.kind)){
        const range=document.createRange();
        range.selectNodeContents(n);
        boxes.push(...Array.from(range.getClientRects(),r=>[r.left,r.top,r.right,r.bottom]));
      }
      return boxes;
    });
  return [surfaces,blocked];
}"""


def intent_windows(data, require, path_ok):
    from collections import defaultdict
    rules=data.get("residual_regions",[])
    require(isinstance(rules,list) and len(rules)<=MAX_WINDOWS,"Too many residual-art windows")
    valid={s["id"]:s["size"] for s in data["scenes"] if s.get("reference") and s.get("layout","fixed")=="fixed"}
    out=defaultdict(list)
    seen=set()
    for r in rules:
        require(isinstance(r,dict) and set(r)=={"id","scene","box","purpose"},
                "A residual region needs id, scene, box and art purpose")
        scene,id,box=r["scene"],r["id"],r["box"]
        require(scene in valid and path_ok(id) and "/" not in id and (scene,id) not in seen and r["purpose"]=="art",
                "Residual region requires unique fixed-scene decorative intent")
        require(isinstance(box,list) and len(box)==4 and all(type(n) is int and n>=0 for n in box),
                "Residual window must be a native [x,y,w,h] box")
        x,y,w,h=box
        sw,sh=valid[scene]
        require(w>=16 and h>=16 and w*h<=MAX_WINDOW_PIXELS and x+w<=sw and y+h<=sh,
                "Residual window is too small, large, or outside native canvas")
        seen.add((scene,id))
        out[scene].append((id,(x,y,x+w,y+h),"intent-window"))
    return out


def quiet_backdrop(reference,before,probe,seed):
    """Need quiet authored pixels and matching untouched space all around the ink."""
    expected=before.crop(probe)
    if any(hi-lo>9 for lo,hi in expected.getextrema()):
        return False
    delta=magnitude(pixel_delta(reference.crop(probe),expected))
    x0,y0,r,b=seed
    ring=[delta.getpixel((x-probe[0],y-probe[1]))
          for y in range(probe[1],probe[3]) for x in range(probe[0],probe[2])
          if x<x0-2 or x>=r+2 or y<y0-2 or y>=b+2]
    return bool(ring) and median(ring)<=2 and max(ring)<=12


def textlike_chain(seed,boxes):
    """A short aligned run of separate marks is not safe to rasterize."""
    known={seed}
    frontier=[seed]
    for x,y,r,b in frontier:
        w,h=r-x,b-y
        for other in boxes:
            if other in known:
                continue
            a,c,d,e=other
            if (.65*h<=e-c<=1.5*h and abs(e-b)<=max(2,h*.2)
                    and 0<=max(a-r,x-d)<=max(w,d-a,10)):
                known.add(other)
                frontier.append(other)
                if len(frontier)>=3:
                    return True
    return False


def scan(reference,before,page,explicit,*,components,box_of,bounds,touching,matte,minimum,maximum):
    discovered,blocked=page.evaluate(JS_WINDOWS)
    protected=[bounds(r) for r in blocked]
    windows=list(explicit)
    for key,rect in discovered:
        x,y,r,b=bounds(rect)
        x,y=max(0,x),max(0,y)
        r,b=min(reference.width,r),min(reference.height,b)
        if r-x>=16 and b-y>=16 and (r-x)*(b-y)<=MAX_WINDOW_PIXELS:
            windows.append((key,(x,y,r,b),"decoration-group"))
    all_found,diagnostics=[],[]
    seen=set()
    neutral=(0,0,0,0)
    for name,window,origin in windows[:MAX_WINDOWS]:
        x0,y0,w1,h1=window
        delta=magnitude(pixel_delta(reference.crop(window),before.crop(window)))
        selected=components((x+x0,y+y0) for y in range(delta.height) for x in range(delta.width)
                            if delta.getpixel((x,y))>=30)
        reasons=Counter()
        accepted=0
        boxes=[(g,box_of(g)) for g in selected[:128] if len(g)>=8]
        bounds_only=[box for _,box in boxes]
        for pixels,seed in boxes[:MAX_PROPOSALS]:
            x,y,r,b=seed
            w,h=r-x,b-y
            if len(pixels)<14 or not (minimum<=min(w,h)<=max(w,h)<=maximum and .5<=w/h<=2):
                reasons["Outside compact graphic envelope"]+=1
                continue
            probe=(x-EDGE,y-EDGE,r+EDGE,b+EDGE)
            if (probe[0]<x0 or probe[1]<y0 or probe[2]>w1 or probe[3]>h1):
                reasons["Ink near an unproven window edge"]+=1
                continue
            if any(touching(probe,v,2) for v in protected):
                reasons["Would overlap existing live text, control or artwork"]+=1
                continue
            # Repeated, similarly tall marks along a baseline might be an
            # unknown word. Abstain rather than treating a letter as an icon.
            if textlike_chain(seed,bounds_only):
                reasons["Aligned neighboring marks may be live text"]+=1
                continue
            if origin=="decoration-group":
                # Automatic off-label proposals demand chromatic paint;
                # monochrome marks need explicit decorative intent.
                colors=[reference.getpixel(p) for p in pixels]
                if sum(max(c)-min(c)>=40 for c in colors)*3<len(colors):
                    reasons["Unhinted monochrome mark is ambiguous"]+=1
                    continue
            if not quiet_backdrop(reference,before,probe,seed):
                reasons["Authored underlay is busy or unsupported by nearby reference pixels"]+=1
                continue
            result,reason=matte(reference,before,probe,neutral)
            if not result:
                reasons[reason]+=1
                continue
            box,image,strength=result
            if (box[0]<probe[0] or box[1]<probe[1] or box[2]>probe[2] or box[3]>probe[3]):
                reasons["Matte exceeded the verified quiet guard"]+=1
                continue
            under=before.crop(box)
            raw=under.convert("RGBA")
            assembled=Image.alpha_composite(raw,image).convert("RGB")
            source=reference.crop(box)
            original=error(pixel_delta(source,under))
            fitted=error(pixel_delta(source,assembled))
            if fitted>=original:
                reasons["Matte proxy does not improve the crop"]+=1
                continue
            digest=hashlib.sha256(str(image.size).encode()+image.tobytes()).hexdigest()[:12]
            if (box,digest) in seen:
                continue
            seen.add((box,digest))
            all_found.append((box,image,original-fitted,digest,name,origin,original,fitted,probe))
            accepted+=1
        if not accepted and not reasons:
            reasons["No additional isolated residual with sufficient evidence"]+=1
        diagnostics.append({"region":name,"intent":origin,"proposed":accepted,"skipped":dict(sorted(reasons.items()))})
    all_found.sort(key=lambda c:(-c[2],c[0][1],c[0][0],c[3],c[4]))
    return all_found[:MAX_PROPOSALS],diagnostics
