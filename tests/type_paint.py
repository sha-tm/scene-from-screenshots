"""Accuracy-only RGB and phase proof using explicitly synthetic source text."""
import argparse
import base64
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw


def exercise(root, command):
    sys.path.insert(0,str(Path(command[1]).parent))
    from type_paint import infer_ink

    def write(path,data):
        path.write_text(json.dumps(data),encoding="utf-8")
        return path

    def run(*parts):
        proc=subprocess.run([*command,*map(str,parts)],capture_output=True,text=True,timeout=200)
        assert not proc.returncode,(parts,proc.stdout,proc.stderr)
        return proc.stdout

    bg=Image.new("RGB",(52,24),"#f3f5f8")
    painted,ref=bg.copy(),bg.copy()
    for b in ((8,7,14,16),(24,7,31,16)):
        ImageDraw.Draw(painted).rectangle(b,fill="#1b3568")
        ImageDraw.Draw(ref).rectangle(b,fill="#1a3567")
    assert infer_ink(painted,ref,bg)[0]=="#1a3567"
    mixed=ref.copy()
    ImageDraw.Draw(mixed).rectangle((24,7,31,16),fill="#2a2557")
    assert infer_ink(painted,mixed,bg)[0] is None
    bg.putpixel((0,0),(255,255,255))
    assert infer_ink(painted,ref,bg)[0] is None

    fixture=Path(__file__).with_name("fixtures")
    (root/"face.woff").write_bytes(base64.b64decode((fixture/"type-open-bold.woff.b64").read_bytes()))
    shutil.copyfile(fixture/"type-open-sans-license.txt",root/"license.txt")
    (root/"font.css").write_text(".caption {font-size:27px;line-height:30px;color:#1b3568}")
    truth={"version":1,"fonts":{"licensed-bold":{"file":"face.woff","weight":700,"license":"license.txt"}},
           "css":"font.css","scenes":[]}
    for i,scene in enumerate(("paint","phase")):
        truth["scenes"].append({"id":scene,"size":[280,90],"background":"#f3f5f8","nodes":[
            {"id":"caption","kind":"text","class":"caption","font":"licensed-bold",
             "box":[28,18,225,57],"text":"TYPE CHECK NOW",
             "typography":{"ink":"#1a3567","x":0.625 if i else 0,"y":0}}]})
    run("build",write(root/"truth.json",truth),root/"truth")
    paint_ref=Image.open(root/"truth/proof/paint--native-render.png").convert("RGB")
    phase_ref=Image.open(root/"truth/proof/phase--native-render.png").convert("RGB")
    assert paint_ref.tobytes()!=phase_ref.tobytes(),"Phase source must actually differ"
    draft=deepcopy(truth)
    draft["type_groups"]=[]
    for scene in draft["scenes"]:
        key=scene["id"]
        scene["reference"]=key+".png"
        shutil.copyfile(root/"truth/proof"/(key+"--native-render.png"),root/scene["reference"])
        scene["nodes"][0]["typography"]={}
        draft["type_groups"].append({"id":key,"instances":[{"scene":key,"layer":"caption"}],"fonts":[]})
    state=json.loads(run("trial",write(root/"fit.json",draft),root/"fit","--type-fit"))
    fit=state["type_fit"]
    assert fit["decision"]=="improved" and fit["final"]["paint/native"]==0,fit
    assert fit["final"]["phase/native"]==0,fit
    for o,g in zip(truth["scenes"],fit["groups"]):
        assert g["fitted_ink"]==[{"scene":o["id"],"layer":"caption","color":"#1a3567"}],g
        assert g["target_regions"][o["id"]+"/native"]["after_changed_pixels"]==0,g
    assert fit["groups"][1]["shift_px"][0]!=0,fit
    assert (root/"fit"/state["accepted"]["preview"]).is_file()
    print("PASS: verified solid RGB + native fractional phase exact; mixed paint and uncertain background abstain")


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
