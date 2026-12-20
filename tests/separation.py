"""One screenshot, independent ownership versus indistinguishable flattened replay."""
import argparse
from copy import deepcopy
from math import sin
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from PIL import Image, ImageChops, ImageDraw
from playwright.sync_api import sync_playwright


def exercise(root, command, executable, textured=False):
    root.mkdir(exist_ok=True)
    def write(name, data):
        path = root / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def call(*args, expected=0):
        proc = subprocess.run([*command, *map(str,args)], cwd=root, text=True,
                              capture_output=True, timeout=160)
        assert proc.returncode == expected, (args,proc.stderr,proc.stdout)
        return proc.stdout

    w,h=244,157
    setting=Image.new("RGB",(w,h))
    def terrain(x,y):
        if not textured:
            return 34+x//2,46+y,77+(x+y)//3
        horizon=73+int(5*sin(x*.04))
        texture=int(10*sin(x*.31)*sin(y*.17) + 4*sin((x+y)*.63))
        if y<horizon:
            return (62+texture+y//3,111+texture+y//4,155+texture+y//6)
        return (72+texture+y//6,82+texture+x//14,63+texture+y//6)
    setting.putdata([terrain(x,y) for y in range(h) for x in range(w)])
    setting.save(root/"truth-setting.png")
    points=[(4,83),(8,39),(19,12),(30,5),(47,11),(56,29),(60,83)]
    if textured:
        points=[(6,87),(13,69),(5,47),(11,43),(16,23),(24,10),(34,5),(41,19),
                (52,15),(60,39),(52,54),(61,66),(56,86),(46,88),(32,76),(24,88)]
    hero=Image.new("RGBA",(66,94))
    ImageDraw.Draw(hero).polygon(points,fill="#e24f42")
    ImageDraw.Draw(hero).ellipse((22,20,45,43),fill="#f8c679")
    hero.save(root/"truth-hero.png")
    hero_poly=[[30+x,34+y] for x,y in points]
    truth={"version":1,"assets":{
        "setting-asset":{"role":"background","variants":{"main":{"file":"truth-setting.png"}}},
        "hero-asset":{"role":"art","variants":{"main":{"file":"truth-hero.png"}}}},
        "scenes":[{"id":"scene","layout":"fixed","size":[w,h],"nodes":[
            {"id":"setting","kind":"art","asset":"setting-asset","variant":"main","box":[0,0,w,h]},
            {"id":"hero","kind":"art","asset":"hero-asset","variant":"main","box":[30,34,66,94]},
            {"id":"control","kind":"group","fill":"#253047","box":[137,99,87,31],"children":[
                {"id":"label","kind":"text","text":"LIVE","box":[7,5,71,22],"color":"#ffffff"}]}]}]}
    call("build",write("truth.json",truth),"truth")
    reference=root/"screen shot.png"
    shutil.copyfile(root/"truth/proof/scene--native-render.png",reference)
    with Image.open(reference) as im:
        original=im.convert("RGB")
    pre=write("cut plan.json",{"reference":reference.name,"regions":[
        {"id":"hero","mode":"cutout","points":hero_poly},
        {"id":"control","mode":"underfill","points":[[137,99],[223,99],[223,129],[137,129]]}]})
    prepared=json.loads(call("separate",pre,"prepared"))
    if textured:
        broad=write("too wide.json",{"reference":reference.name,"regions":[
            {"id":"wipe","mode":"underfill","points":[[1,1],[w-2,1],[w-2,h-2],[1,h-2]]}]})
        call("separate",broad,"wipe",expected=1)
        assert not (root/"wipe").exists()
    assert prepared["status"]=="draft" and len(prepared["visible_holdout_mae"])==4
    with Image.open(root/"prepared/setting.png") as im:
        cleared=im.convert("RGB")
    with Image.open(root/"prepared/inferred-mask.png") as im:
        inferred=im.convert("L")
    changed=ImageChops.difference(original,cleared)
    assert changed.getbbox()
    assert not ImageChops.multiply(changed,Image.merge("RGB",[ImageChops.invert(inferred)]*3)).getbbox()
    controlled_hidden=ImageChops.difference(cleared,setting).histogram(mask=inferred)
    inferred_pixels=inferred.histogram()[255]
    hidden_mae=sum((i%256)*count for i,count in enumerate(controlled_hidden))/(3*inferred_pixels)
    bound=16 if textured else 2
    assert hidden_mae<bound,(prepared,hidden_mae)
    print("Inpainting synthetic", "texture" if textured else "gradient",
          prepared["visible_holdout_mae"], "selected",prepared["method"],
          "known hidden MAE",round(hidden_mae,4))

    positive=deepcopy(truth)
    scene=positive["scenes"][0]
    scene["reference"]=reference.name
    scene["separation"]={"setting":"setting","inferred_mask":"prepared/inferred-mask.png","families":[
        {"id":"hero","owner":"hero","box":[30,34,66,94]},
        {"id":"control","owner":"control","box":[137,99,87,31]}]}
    positive["assets"]["setting-asset"]["variants"]["main"]["file"]="prepared/setting.png"
    cut=prepared["cutouts"]["hero"]
    positive["assets"]["hero-asset"]["variants"]["main"]["file"]="prepared/"+cut["file"]
    scene["nodes"][1]["box"]=cut["box"]
    result=json.loads(call("trial",write("positive.json",positive),"positive"))
    assert result["delivery"]["status"]=="draft" and result["accepted"]
    kit=root/"positive"/result["accepted"]["kit"]
    proof=json.loads((kit/"proof.json").read_text())
    own=proof["ownership"]["scene"]
    assert own["status"]=="review-required" and all(r["removal_changed_pixels"]>0 for r in own["families"])
    assert own["families"][0]["moved_changed_pixels"]>0
    assert (kit/own["families"][0]["source_overlay"]).is_file()
    assert own["families"][0]["edge_context"]=="review-required"
    assert (kit/own["families"][1]["panel_only"]).is_file()
    assert all(r["outside_owner_significant_pixels"]==0 for r in own["families"])
    assert (kit/own["setting"]["inferred"]).is_file()
    assert all((kit/path).exists() for path in own["files"])
    archived=root/"review.zip"
    assert "draft" in subprocess.run([*command,"archive",str(kit),str(archived)],cwd=root,
                                      text=True,capture_output=True,timeout=60).stderr
    assert not archived.exists()
    call("archive",kit,archived,"--draft")
    with zipfile.ZipFile(archived) as package:
        assert own["setting"]["render"] in package.namelist()
        assert package.read("REVIEW-STATUS.txt").startswith(b"DRAFT:")
    preview=root/"positive"/result["accepted"]["preview"]
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH",str(Path(sys.prefix)/".browsers"))
    with sync_playwright() as pw,pw.chromium.launch(executable_path=executable) as chrome:
        page=chrome.new_page(offline=True)
        page.goto(preview.as_uri())
        frame=page.frame_locator("#frame")
        hero_layer=frame.locator('[data-layer="hero"]')
        hero_layer.wait_for()
        page.get_by_text("Draft.",exact=True).wait_for()
        page.get_by_role("img",name="Setting only",exact=True).wait_for()
        page.get_by_label("Setting only",exact=True).check()
        assert hero_layer.evaluate("n=>getComputedStyle(n).visibility")=="hidden"
        assert frame.locator('[data-layer="setting"]').is_visible()
        page.get_by_label("Setting only",exact=True).uncheck()
        assert hero_layer.is_visible()
    assert "<title>scene (draft)</title>" in (kit/"scenes/scene.html").read_text().lower()

    # Replay is not a raw full reference copy: one baked area is omitted from the
    # backdrop and painted by its genuine owner. The hero remains baked twice.
    negative=deepcopy(truth)
    scene=negative["scenes"][0]
    scene["reference"]=reference.name
    scene["separation"]=deepcopy(positive["scenes"][0]["separation"])
    fake=original.copy()
    fake.paste(setting.crop((137,99,224,130)),(137,99))
    if textured:
        # A one-channel encoding change must not let the baked figure pass.
        x,y=61,66
        c=fake.getpixel((x,y))
        fake.putpixel((x,y),(c[0]+1,c[1],c[2]))
    fake.save(root/"baked.png")
    negative["assets"]["setting-asset"]["variants"]["main"]["file"]="baked.png"
    fail=json.loads(call("trial",write("negative.json",negative),"negative"))
    badkit=root/"negative"/fail["accepted"]["kit"]
    negative_proof=json.loads((badkit/"proof.json").read_text())
    assert negative_proof["views"]["scene/native"]["changed_pixels"]==0
    rejection=negative_proof["ownership"]["scene"]
    assert rejection["status"]=="rejected", rejection
    assert rejection["families"][0]["removal_changed_pixels"]==int(textured)
    assert rejection["families"][0]["removal_significant_pixels"]==0
    assert fail["delivery"]["rejected_ownership"]==["scene"]
    print("PASS: genuine separation remains review-required, pixel-exact baked duplicate rejected")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--kit",type=Path,required=True)
    parser.add_argument("--browser",type=Path)
    parser.add_argument("--keep",type=Path)
    args=parser.parse_args()
    command=[sys.executable,str(args.kit.resolve())]+(["--browser",str(args.browser.resolve())] if args.browser else [])
    if args.keep:
        args.keep.mkdir()
        for name,textured in (("gradient",False),("texture",True)):
            exercise(args.keep.resolve()/name,command,str(args.browser.resolve()) if args.browser else None,textured)
    else:
        with tempfile.TemporaryDirectory() as work:
            for name,textured in (("gradient",False),("texture",True)):
                exercise(Path(work)/name,command,str(args.browser.resolve()) if args.browser else None,textured)
