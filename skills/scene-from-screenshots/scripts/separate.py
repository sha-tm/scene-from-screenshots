"""Conservative underpaint and reusable cutouts from coarse screenshot envelopes."""
import json

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageMath


def spread(image, mask):
    """Fill from nearby visible pixels, never sample covered pixels."""
    known = ImageChops.invert(mask)
    masked = [ImageChops.multiply(channel, known) for channel in image.split()]
    channels = [Image.new("L", image.size) for _ in range(3)]
    unfilled = mask
    radius = 4
    while unfilled.getbbox():
        blur = ImageFilter.BoxBlur(radius)
        weight = known.filter(blur)
        # Keep the first radius with a nontrivial amount of visible support.
        use = ImageChops.multiply(unfilled, weight.point(lambda x: 255 if x >= 8 else 0))
        denom = weight.point(lambda x: max(1, x))
        for dst, src in zip(channels, masked):
            avg = ImageMath.lambda_eval(lambda i: i["a"] * 255 / i["b"], a=src.filter(blur), b=denom)
            dst.paste(avg.convert("L"), mask=use)
        unfilled = ImageChops.subtract(unfilled,use)
        if radius >= 2 * max(image.size):
            if unfilled.getbbox():
                raise ValueError("Too little unobstructed setting to infer an underpaint")
            break
        radius *= 2
    return Image.composite(Image.merge("RGB",channels),image,mask)


def interpolate(image, mask, backup, vertical=False):
    """Interpolate along scanline runs bracketed by visible painted edges."""
    if vertical:
        op = Image.Transpose.TRANSPOSE
        return interpolate(image.transpose(op),mask.transpose(op),backup.transpose(op)).transpose(op)
    w,h=image.size
    binary=mask.tobytes()
    rgb=image.tobytes()
    out=bytearray(backup.tobytes())
    for y in range(h):
        row=y*w
        x=0
        while x<w:
            if not binary[row+x]:
                x+=1
                continue
            start=x
            while x<w and binary[row+x]:
                x+=1
            if start==0 or x==w:
                continue  # Do not extend an unbracketed boundary pixel forever.
            a=(row+start-1)*3
            b=(row+x)*3
            n=x-start+1
            for j in range(1,n):
                i=a+3*j
                for c in range(3):
                    out[i+c]=((n-j)*rgb[a+c]+j*rgb[b+c]+n//2)//n
    return Image.frombytes("RGB",image.size,bytes(out))


def candidates(image, mask):
    base=spread(image,mask)
    return {
        "local-average":base,
        "horizontal":interpolate(image,mask,base),
        "vertical":interpolate(image,mask,base,vertical=True),
    }


def underpaint(image, mask):
    # A withheld strip measures only *visible*, nearby texture, never hidden truth.
    expanded=mask.filter(ImageFilter.MaxFilter(13))
    holdout=ImageChops.subtract(expanded,mask)
    visible=holdout.histogram()[255]
    if not visible:
        raise ValueError("Setting mask needs a visible boundary")
    scores={}
    for name,predicted in candidates(image,expanded).items():
        delta=ImageChops.multiply(ImageChops.difference(image,predicted),Image.merge("RGB",[holdout]*3))
        scores[name]=sum((i%256)*count for i,count in enumerate(delta.histogram()))/(3*visible)
    selected=min(scores,key=scores.get)
    return candidates(image,mask)[selected],selected,scores


def carve(source, matte, setting, guard):
    # Guard interior color; remove inferred background contribution at the alpha fringe.
    box=matte.getbbox()
    if not box:
        raise ValueError("No visible artwork remains after other envelopes are removed")
    x,y,r,b=box
    box=(max(0,x-1),max(0,y-1),min(source.width,r+1),min(source.height,b+1))
    out=source.crop(box).convert("RGBA")
    alpha=matte.crop(box)
    out.putalpha(alpha)
    pixels=out.load()
    back=setting.crop(box).load()
    blocked=guard.crop(box).load()
    for y in range(out.height):
        for x in range(out.width):
            r,g,b,a=pixels[x,y]
            if not a or blocked[x,y]:
                pixels[x,y]=(0,0,0,0)
            elif a<255:
                rgb=tuple(max(0,min(255,round((255*v-(255-a)*bg)/a)))
                          for v,bg in zip((r,g,b),back[x,y]))
                pixels[x,y]=(*rgb,a)
    if alpha.getextrema()!=(0,255) or out.getchannel("A").getextrema()!=(0,255):
        raise ValueError("Cutout needs demonstrable transparent margins and opaque interior")
    return box,out


def run(plan, output, *, local, ident):
    data=json.loads(plan.read_text(encoding="utf-8"))
    regions=data["regions"]
    if not isinstance(regions,list) or not 1<=len(regions)<=48:
        raise ValueError("Declare between one and 48 foreground regions")
    with Image.open(local(plan.parent,data["reference"],{".png",".jpg",".jpeg",".webp"})) as src:
        image=src.convert("RGB")
    w,h=image.size
    if min(w,h)<32 or w*h>3_000_000:
        raise ValueError("Separation needs a 32px+ reference of at most 3 megapixels")
    mask=Image.new("L",image.size)
    guard=mask.copy()
    cuts={}
    declared=set()
    for region in regions:
        key=ident(region["id"])
        mode=region["mode"]
        pts=region["points"]
        if (key in declared or mode not in {"cutout","underfill"} or not isinstance(pts,list)
                or not 3<=len(pts)<=80 or any(not isinstance(p,list) or len(p)!=2
                or any(type(v) is not int for v in p) or not 0<=p[0]<w or not 0<=p[1]<h for p in pts)):
            raise ValueError("Use unique mode/id and native integer contour points inside the screenshot")
        declared.add(key)
        layer=Image.new("L",image.size)
        ImageDraw.Draw(layer).polygon([tuple(p) for p in pts],fill=255)
        if layer.histogram()[255]<16:
            raise ValueError(f"Envelope is too small: {key}")
        mask=ImageChops.lighter(mask,layer)
        if mode=="cutout":
            if any(ImageChops.multiply(layer,other).getbbox() for other in cuts.values()):
                raise ValueError("Overlapping cutouts need disjoint visible contours")
            cuts[key]=layer
        else:
            guard=ImageChops.lighter(guard,layer)
    mask=mask.filter(ImageFilter.MaxFilter(5))
    if mask.histogram()[255]>.72*w*h:
        raise ValueError("Too little visible setting; narrow the envelopes or provide an authorized clean plate")
    setting,method,scores=underpaint(image,mask)
    extracted={}
    blocked=guard.filter(ImageFilter.MaxFilter(3))
    for key,layer in cuts.items():
        # Keep a closed, conservative alpha fringe inside the proven underfill margin.
        soft=layer.filter(ImageFilter.GaussianBlur(.65)).point(lambda a: 0 if a<5 else 255 if a>252 else a)
        matte=ImageChops.subtract(soft,blocked)
        box,art=carve(image,matte,setting,blocked)
        extracted[key]=(box,art)
    output.mkdir()
    setting.save(output/"setting.png")
    mask.save(output/"inferred-mask.png")
    result={"status":"draft","setting":"setting.png","inferred_mask":"inferred-mask.png",
            "method":method,"visible_holdout_mae":scores,"inferred_pixels":mask.histogram()[255],
            "note":"Covered setting and matte edges are inferred, not recovered source pixels. Review setting and mattes visually.","cutouts":{}}
    for key,(box,art) in extracted.items():
        x,y,r,b=box
        file=key+"-cutout.png"
        art.save(output/file)
        result["cutouts"][key]={"file":file,"box":[x,y,r-x,b-y]}
    (output/"separation.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    return result
