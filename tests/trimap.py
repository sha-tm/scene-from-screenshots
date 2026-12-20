"""Known noisy soft alpha, plus explicit fail-closed trimap evidence."""
import argparse
import json
from math import cos,pi,sin
from pathlib import Path
import subprocess
import sys
import tempfile

from PIL import Image,ImageChops,ImageDraw,ImageFilter


def assess(root,kit):
    w,h=154,128
    bg=Image.new("RGB",(w,h))
    bg.putdata([tuple(a+round(5*sin(x*.31)*cos(y*.44))+y//12
                      for a in (65,103,156)) for y in range(h) for x in range(w)])
    outline=[(77+int((35+5*sin(5*t))*cos(t)),64+int((41+5*sin(4*t))*sin(t)))
             for t in (i*pi/32 for i in range(64))]
    coarse=outline[::4]
    ring=Image.new("L",(w*4,h*4))
    draw=ImageDraw.Draw(ring)
    draw.polygon([(x*4,y*4) for x,y in outline],fill=255)
    draw.ellipse((70*4,55*4,86*4,72*4),fill=0)
    alpha=ring.resize((w,h),Image.Resampling.LANCZOS)
    truth=Image.new("RGBA",(w,h),(216,102,40))
    truth.putalpha(alpha)
    screenshot=Image.alpha_composite(bg.convert("RGBA"),truth).convert("RGB")
    screenshot.save(root/"graphic original.png")
    hole=[[73,59],[82,59],[82,68],[73,68]]
    roi=ImageChops.subtract(alpha.filter(ImageFilter.MaxFilter(11)).point(lambda a:255 if a else 0),
                             alpha.point(lambda a:255 if a==255 else 0).filter(ImageFilter.MinFilter(11)))
    count=roi.histogram()[255]

    def run(name,edge,source="graphic original.png"):
        region={"id":"ornament","mode":"cutout","points":coarse,"holes":[hole]}
        if edge:
            region["edge_px"]=edge
        spec=root/(name+".json")
        spec.write_text(json.dumps({"reference":source,"regions":[region]}),encoding="utf-8")
        target=root/name
        p=subprocess.run([sys.executable,str(kit),"separate",str(spec),str(target)],capture_output=True,text=True,timeout=60)
        assert not p.returncode,(p.stdout,p.stderr)
        receipt=json.loads(p.stdout)
        art=receipt["cutouts"]["ornament"]
        if source!="graphic original.png":
            return art["edge"],[],receipt
        with Image.open(target/receipt["setting"]) as im:
            setting=im.convert("RGB")
        with Image.open(target/receipt["inferred_mask"]) as im:
            mask=im.convert("L")
        untouched=ImageChops.invert(mask)
        assert not ImageChops.multiply(ImageChops.difference(screenshot,setting),Image.merge("RGB",[untouched]*3)).getbbox()
        x,y,*_=art["box"]
        extracted=Image.new("RGBA",(w,h))
        with Image.open(target/art["file"]) as pasted:
            extracted.paste(pasted,(x,y))
        assert not extracted.getchannel("A").crop((74,60,82,69)).getbbox()
        assert extracted.getpixel((56,64))==(216,102,40,255),extracted.getpixel((56,64))
        errors=[]
        for color in ("black","white"):
            substrate=Image.new("RGBA",(w,h),color)
            reference=Image.alpha_composite(substrate,truth).convert("RGB")
            actual=Image.alpha_composite(substrate,extracted).convert("RGB")
            hist=ImageChops.difference(reference,actual).histogram(mask=roi)
            errors.append(sum((i%256)*v for i,v in enumerate(hist))/(3*count))
        return art["edge"],errors,receipt

    legacy,old,_=run("coarse",0)
    refined,new,report=run("trimap",6)
    print("black/white fringe RGB values",old,"->",new,"edge",refined,flush=True)
    assert legacy["decision"]=="coarse-only" and refined["decision"]=="refined",refined
    assert all(a<b for a,b in zip(new,old)),(old,new)
    print("setting held errors",report["visible_holdout_mae"],"selected",report["method"],flush=True)

    Image.new("RGB",(w,h),(70,90,110)).save(root/"flat.png")
    flat,_,_=run("abstained",4,"flat.png")
    assert flat["decision"]=="abstain" and "color evidence" in flat["reason"],flat
    sys.path.insert(0,str(kit.parent))
    from trimap import refine
    contour=Image.new("L",(54,54))
    ImageDraw.Draw(contour).rectangle((14,14,39,39),fill=255)
    filled=Image.new("RGB",contour.size,"#d44e32")
    setting=Image.new("RGB",contour.size,"#355277")
    result,edge=refine(filled,setting,contour,Image.new("L",contour.size),4)
    assert result is None and edge["reason"]=="Foreground reaches the outer trimap rim",edge
    print("PASS: true hole, low-contrast abstention and all-opaque rim abstention",flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--kit",type=Path,required=True)
    args=p.parse_args()
    with tempfile.TemporaryDirectory() as work:
        assess(Path(work),args.kit.resolve())
