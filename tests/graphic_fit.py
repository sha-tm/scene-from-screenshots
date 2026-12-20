"""One-command graphic extraction from references; only synthetic art here."""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright


def exercise(root, command, browser):
    def run(*parts):
        proc=subprocess.run([*command,*map(str,parts)],capture_output=True,text=True,timeout=140)
        assert not proc.returncode, (parts,proc.stdout,proc.stderr)
        return proc.stdout

    def write(filename,data):
        path=root/filename
        path.write_text(json.dumps(data),encoding="utf-8")
        return path

    mark=Image.new("RGBA",(24,24))
    d=ImageDraw.Draw(mark)
    d.ellipse((2,2,21,21),outline="#edf8ff",width=2)
    d.line((6,12,18,12),fill="#edf8ff",width=2)
    d.line((12,6,12,18),fill="#edf8ff",width=2)
    mark.save(root/"seed.png")
    (root/"theme.css").write_text("""
      .label { font:600 19px/26px Arial,sans-serif; text-align:left; color:#edf8ff; }
      .wide-type { font:700 26px/26px Georgia,serif; color:#edf8ff }
      .narrow-type { font:400 19px/26px Arial,sans-serif; color:#edf8ff }
    """)
    truth={"version":1,"css":"theme.css","assets":{"source-mark":{"variants":{"one":{"file":"seed.png"}}}},"scenes":[]}
    for name in ("wide","narrow"):
        truth["scenes"].append({"id":name,"size":[220,144],"background":"#20354c","nodes":[
            {"id":"label","kind":"button","class":"label","text":"Language","role":"ui","box":[49,22,145,30]},
            {"id":"ordinary","kind":"text","class":"wide-type","text":"Editable words","box":[45,103,170,28]},
            {"id":"mark","kind":"art","asset":"source-mark","role":"ui","alt":"","box":[15,26,24,24]}]})
    (root/"theme.css").write_text((root/"theme.css").read_text()+".label {border:0;padding:0;background:none}")
    run("build",write("truth.json",truth),root/"truth")
    draft=deepcopy(truth)
    del draft["assets"]
    for s in draft["scenes"]:
        key=s["id"]
        s["nodes"].pop()
        s["nodes"][1]["class"]="narrow-type"  # This is real text in the wrong font.
        s["reference"]=key+".png"
        shutil.copyfile(root/"truth/proof"/(key+"--native-render.png"),root/s["reference"])
    source=write("draft.json",draft)
    original=source.read_bytes()
    session=root/"check"
    report=json.loads(run("trial",source,session,"--graphic-fit"))
    fit=report["graphic_fit"]
    assert fit["decision"]=="improved", fit
    assert len(fit["trials"])==1 and fit["trials"][0]["unrelated_changed_pixels"]==0, fit
    assert all(fit["final"][key] < value for key,value in fit["baseline"].items()), fit
    assert source.read_bytes()==original
    accepted=json.loads((root/fit["accepted_spec"]).read_text())
    assert len(accepted["assets"])==1, accepted
    asset=next(iter(accepted["assets"].values()))
    assert len(asset["variants"])==1, asset
    rgba=Image.open(root/next(iter(asset["variants"].values()))["file"])
    assert rgba.mode=="RGBA" and rgba.getchannel("A").getextrema()[0]==0
    for s in accepted["scenes"]:
        assert s["nodes"][0]["text"]=="Language" and s["nodes"][0]["kind"]=="button"
        assert s["nodes"][1]["text"]=="Editable words" and s["nodes"][1]["class"]=="narrow-type"
        assert s["nodes"][2]["kind"]=="art" and not s["nodes"][2]["alt"]
    with sync_playwright() as pw,pw.chromium.launch(executable_path=browser) as chromium:
        page=chromium.new_page(viewport={"width":390,"height":800})
        page.goto((session/report["accepted"]["preview"]).as_uri())
        frame=page.frame_locator("#frame")
        button=frame.get_by_role("button",name="Language",exact=True)
        button.wait_for()
        page.get_by_label("Paint order").select_option("label")
        page.get_by_label("Edit selected text").fill("Choose language")
        frame.get_by_role("button",name="Choose language",exact=True).wait_for()
        page.get_by_role("button",name="Reset changes").click()
        button.wait_for()

    # Authored slot knows a text symbol is only a placeholder for a meaningful
    # graphic. Unlike a mixed label, its replacement needs an accessible alt.
    mono=deepcopy(truth)
    mono["scenes"]=mono["scenes"][:1]
    mono["scenes"][0]["nodes"]=[{"id":"mark","kind":"art","asset":"source-mark","box":[25,27,24,24]}]
    run("build",write("solo-truth.json",mono),root/"solo-truth")
    del mono["assets"]
    mono["scenes"][0].update(reference="solo.png",nodes=[
         {"id":"placeholder","kind":"text","text":"◎","class":"label","box":[29,25,32,28]}])
    mono["graphic_hints"]=[{"scene":"wide","layer":"placeholder","side":"left","placeholder":"◎",
                            "alt":"Navigation","region":[19,20,36,38]}]
    shutil.copyfile(root/"solo-truth/proof/wide--native-render.png",root/"solo.png")
    rep=json.loads(run("trial",write("solo.json",mono),root/"solo","--graphic-fit"))
    assert rep["graphic_fit"]["decision"]=="improved", rep["graphic_fit"]
    result=json.loads((root/rep["graphic_fit"]["accepted_spec"]).read_text())
    assert result["scenes"][0]["nodes"][-1]["alt"]=="Navigation"

    # A clipped source mark cannot be safely unmatted.
    clipped=deepcopy(mono)
    im=Image.new("RGB",(220,144),"#20354c")
    im.paste(mark,(-7,27),mark)
    im.save(root/"clip.png")
    clipped["scenes"][0]["reference"]="clip.png"
    clipped["graphic_hints"][0]["region"]=[0,20,32,38]
    out=json.loads(run("trial",write("clip.json",clipped),root/"clipped","--graphic-fit"))
    assert out["graphic_fit"]["decision"]=="unchanged",out["graphic_fit"]
    assert out["graphic_fit"]["baseline"]==out["graphic_fit"]["final"]
    textured=deepcopy(mono)
    im=Image.new("RGB",(220,144),"#20354c")
    draw=ImageDraw.Draw(im)
    for x in range(18,58,2):
        draw.line((x,19,x,63),fill="#6077a1")
    im.paste(mark,(25,27),mark)
    im.save(root/"texture.png")
    textured["scenes"][0]["reference"]="texture.png"
    out=json.loads(run("trial",write("texture.json",textured),root/"texture","--graphic-fit"))
    assert out["graphic_fit"]["decision"]=="unchanged",out["graphic_fit"]
    print("PASS: reusable alpha, live text/button, accessible alt, clipped/uncertain matte abstention")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--kit",type=Path,required=True)
    p.add_argument("--browser",type=Path)
    p.add_argument("--keep",type=Path)
    cfg=p.parse_args()
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH",str(Path(sys.prefix)/".browsers"))
    browser=str(cfg.browser.resolve()) if cfg.browser else None
    cmd=[sys.executable,str(cfg.kit.resolve())]+(["--browser",browser] if browser else [])
    if cfg.keep:
        cfg.keep.mkdir()
        exercise(cfg.keep.resolve(),cmd,browser)
    else:
        with tempfile.TemporaryDirectory() as work:
            exercise(Path(work),cmd,browser)
