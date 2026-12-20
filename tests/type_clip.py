"""Font metrics may exceed the box; real clipped text must still be rejected."""
import argparse
import base64
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from PIL import Image
from playwright.sync_api import sync_playwright


def exercise(root, command, browser_path):
    sys.path.insert(0,str(Path(command[1]).parent))
    from type_fit import View, JS_STATE

    def write(name,data):
        path=root/name
        path.write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8")
        return path

    def run(*parts):
        proc=subprocess.run([*command,*map(str,parts)],capture_output=True,text=True,timeout=200)
        assert not proc.returncode,(parts,proc.stdout,proc.stderr)
        return proc.stdout

    fixture=Path(__file__).with_name("fixtures")
    fonts={}
    for id,file,license,w in (
            ("noto-arabic","type-noto-arabic","type-noto-arabic-license.txt",400),
            ("open-bold","type-open-bold","type-open-sans-license.txt",700)):
        (root/(id+".woff")).write_bytes(base64.b64decode((fixture/(file+".woff.b64")).read_bytes()))
        shutil.copyfile(fixture/license,root/license)
        fonts[id]={"file":id+".woff","weight":w,"license":license}
    truth={"version":1,"fonts":fonts,"scenes":[
        {"id":"arabic","size":[520,112],"background":"#ffffff","nodes":[
            {"id":"label","kind":"text","box":[40,20,440,64],"font":"noto-arabic",
             "text":"مرحبا بالعالم العربي","typography":{"size":27,"leading":40}}]},
        {"id":"latin","size":[520,112],"background":"#ffffff","nodes":[
            {"id":"label","kind":"text","box":[40,20,440,64],"font":"open-bold",
             "text":"TYPE CHECK NOW","typography":{"size":27,"leading":40}}]}]}
    tight=deepcopy(truth["scenes"][1])
    tight.update(id="tight",size=[240,40])
    tight["nodes"][0].update(box=[8,1,220,38],
                             typography={"size":27,"leading":30})
    truth["scenes"].append(tight)
    run("build",write("truth.json",truth),root/"truth")
    draft=deepcopy(truth)
    draft["scenes"]=draft["scenes"][:1]
    draft["scenes"][0]["reference"]="arabic.png"
    shutil.copyfile(root/"truth/proof/arabic--native-render.png",root/"arabic.png")
    node=draft["scenes"][0]["nodes"][0]
    node.pop("font")
    node["typography"]["size"]=24
    draft["type_groups"]=[{"id":"arabic","instances":[{"scene":"arabic","layer":"label"}],
                           "fonts":["noto-arabic"]}]
    state=json.loads(run("trial",write("draft.json",draft),root/"fit","--type-fit"))
    fit=state["type_fit"]
    case=fit["groups"][0]
    assert fit["final"]["arabic/native"]==0 and case["face"]=="noto-arabic",fit
    region=case["target_regions"]["arabic/native"]
    assert region["unclipped_paint_verified"] and region["after_changed_pixels"]==0,region

    clipped=deepcopy(truth)
    (root/"clipped.css").write_text(".text {clip-path:inset(0px 0px 40px 0px)}\n",encoding="utf-8")
    clipped["css"]="clipped.css"
    run("build",write("clipped.json",clipped),root/"clipped")
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH",str(Path(sys.prefix)/".browsers"))
    with sync_playwright() as pw,pw.chromium.launch(executable_path=browser_path) as chromium:
        page=chromium.new_page(viewport={"width":520,"height":112})
        for folder,key,forced,ok in (("truth","arabic",True,True),
                                     ("clipped","arabic",True,False),
                                     ("clipped","latin",False,False)):
            page.goto((root/folder/"scenes"/(key+".html")).as_uri())
            page.evaluate("document.fonts.ready")
            view=View.__new__(View)
            view.page,view.paths,view.full_captures=page,["label"],0
            view._snap=lambda:Image.open(io.BytesIO(page.screenshot())).convert("RGB")
            assert view.clipping_guard(view.snap(),forced)==(ok,True),(folder,key)
            margin=page.evaluate(JS_STATE,[["label"],True])["text"][0][4]
            assert margin>2 if key=="arabic" else margin<=2,(key,margin)
        page.set_viewport_size({"width":240,"height":40})
        page.goto((root/"truth/scenes/tight.html").as_uri())
        page.evaluate("document.fonts.ready")
        snapshot=view.snap()
        assert view.clipping_guard(snapshot)==(True,False)
        # Tight stock-canvas bounds are not evidence of authored clipping.
        rect=page.evaluate("""()=>document.querySelector('[data-layer="label"]').getBoundingClientRect().top""")
        assert rect<8,rect
    print("PASS: invisible ascenders accepted; clipped Arabic and nominally-safe Latin rejected")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--kit",type=Path,required=True)
    p.add_argument("--browser",type=Path)
    args=p.parse_args()
    browser=str(args.browser.resolve()) if args.browser else None
    command=[sys.executable,str(args.kit.resolve())]+(["--browser",browser] if browser else [])
    with tempfile.TemporaryDirectory() as work:
        exercise(Path(work),command,browser)
