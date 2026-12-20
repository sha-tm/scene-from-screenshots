"""Fresh dual-background proof and near-duplicate rejection on authored controls."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from PIL import Image,ImageDraw


def exercise(root, command):
    def write(path,data):
        path.write_text(json.dumps(data),encoding="utf-8")
        return path

    def run(*a):
        p=subprocess.run([*command,*map(str,a)],check=False,capture_output=True,text=True,timeout=240)
        assert not p.returncode,(a,p.stdout,p.stderr)
        return p.stdout

    def source(name,different):
        p=root/(name+".png")
        im=Image.new("RGBA",(26,26))
        d=ImageDraw.Draw(im)
        for i,alpha in enumerate((58,114,198,255),2):
            d.ellipse((i,i,25-i,25-i),fill=(234,111,25,alpha))
        d.polygon([(10,8),(17,11),(14,18),(9,15)],fill="#126dd1" if not different else "#35c970")
        im.save(p)
        return p.name

    primary=source("source",False)
    alternate=source("alternate",True)
    base={"version":1,"scenes":[]}
    for key,bg in (("dark","#173a58"),("light","#eef3ef")):
        base["scenes"].append({"id":key,"layout":"fixed","size":[120,88],"background":bg,"nodes":[
            {"id":"decor","kind":"group","role":"decoration","box":[12,12,93,61]}]})
    for group in ("same","different"):
        truth=deepcopy(base)
        truth["assets"]={"badge":{"role":"decoration",
                                 "variants":{"main":{"file":primary},"alt":{"file":alternate}}}}
        offsets=((24,24),(62,32))
        for idx,(s,(x,y)) in enumerate(zip(truth["scenes"],offsets)):
            s["nodes"].append({"id":"source","kind":"art","asset":"badge",
                               "variant":"alt" if idx and group=="different" else "main",
                               "role":"decoration","class":"graphic-overlay","box":[x,y,26,26]})
        run("build",write(root/(group+"-truth.json"),truth),root/(group+"-truth"))
        draft=deepcopy(base)
        for s in draft["scenes"]:
            key=s["id"]
            s["reference"]=group+"-"+key+".png"
            shutil.copyfile(root/(group+"-truth")/"proof"/(key+"--native-render.png"),root/s["reference"])
        state=json.loads(run("trial",write(root/(group+".json"),draft),root/group,"--graphic-fit"))
        fit=state["graphic_fit"]
        receipts=[r for t in fit["trials"] if t["decision"]=="accepted" for r in t["graphics"]]
        ids={r["asset"] for r in receipts}
        assert len(receipts)==2,(group,fit)
        if group=="same":
            proof=fit["sharing"]
            assert proof["decision"]=="accepted" and len(ids)==1,fit
            assert len(proof["placements"])==2 and all(all(x<=y for x,y in zip(
                d["shared_rgb_sum_and_pixels"],d["standalone_rgb_sum_and_pixels"])) for d in proof["placements"]),proof
        else:
            assert len(ids)==2 and fit.get("sharing",{}).get("decision")!="accepted",fit
        print(group,fit["baseline"],"→",fit["final"],"asset IDs",len(ids),fit.get("sharing"),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--kit",type=Path,required=True)
    p.add_argument("--browser",type=Path)
    p.add_argument("--keep",type=Path)
    args=p.parse_args()
    command=[sys.executable,str(args.kit.resolve())]+(["--browser",str(args.browser.resolve())] if args.browser else [])
    if args.keep:
        args.keep.mkdir()
        exercise(args.keep.resolve(),command)
    else:
        with tempfile.TemporaryDirectory() as work:
            exercise(Path(work),command)
