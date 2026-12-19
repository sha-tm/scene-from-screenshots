"""Controlled test: missing art never licenses a full screenshot or live-word bake."""
import argparse
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from PIL import Image,ImageChops,ImageDraw
from playwright.sync_api import sync_playwright


def exercise(root, command, executable):
    def write(p,data):
        p.write_text(json.dumps(data),encoding="utf-8")
        return p

    def run(*a):
        p=subprocess.run([*command,*map(str,a)],check=False,capture_output=True,text=True,timeout=240)
        assert not p.returncode,(a,p.stdout,p.stderr)
        return p.stdout

    w,h=228,128
    doc={"version":1,"scenes":[]}
    def label():
        return {"id":"caption","kind":"text","role":"ui","box":[18,87,180,24],
                "text":"LIVE LABEL","typography":{"size":15}}
    for key in ("first","second","busy","alpha"):
        surface={"id":"surface","kind":"group","role":"decoration" if key!="second" else "layer",
                 "box":[18,12,164,58]}
        board=[surface,label()]
        if key=="busy":
            pattern=Image.new("RGB",(w,h),"#edf0f4")
            d=ImageDraw.Draw(pattern)
            for x in range(10,195,5):
                d.rectangle((x,8,x+4,75),fill=("#bcbcc9" if x%10 else "#f0e2d5"))
            pattern.save(root/"pattern.png")
            doc["assets"]={"background":{"role":"background","variants":{"default":{"file":"pattern.png"}}}}
            board.insert(0,{"id":"texture","kind":"art","asset":"background","variant":"default",
                            "role":"background","box":[0,0,w,h]})
        doc["scenes"].append({"id":key,"size":[w,h],
                              "background":"#eaeff5" if key=="alpha" else "#edf0f4","nodes":board})
    run("build",write(root/"bare.json",doc),root/"bare")
    icon=Image.new("RGBA",(24,24))
    d=ImageDraw.Draw(icon)
    d.ellipse((2,2,21,21),fill="#f57b16")
    d.polygon([(10,3),(18,7),(15,19),(8,18),(6,11)],fill="#1a75de")
    for key,(x,y) in {"first":(54,24),"second":(108,28),"busy":(53,26)}.items():
        source=Image.open(root/"bare"/"proof"/(key+"--native-render.png")).convert("RGBA")
        source.alpha_composite(icon,(x,y))
        # Deliberately plant a separate suspicious missing multi-mark run
        # inside the second caller window. It must not be a graphic.
        if key=="second":
            painter=ImageDraw.Draw(source)
            for left in (143,155,167):
                painter.rectangle((left,32,left+7,43),fill="#1d2730")
        if key=="first":
            # A chromatic residual overlapping actual authored live text
            # is protected even when the caller approves the coarse area.
            source.alpha_composite(icon,(43,84))
        source.convert("RGB").save(root/(key+".png"))
        next(s for s in doc["scenes"] if s["id"]==key)["reference"]=key+".png"
    # Fourth case: anti-aliased constant-color foreground, with known
    # source alpha only because this is deliberately synthetic.
    base=Image.open(root/"bare"/"proof"/"alpha--native-render.png").convert("RGBA")
    mask=Image.new("L",(w*4,h*4))
    ImageDraw.Draw(mask).polygon([(180,84),(231,126),(185,192),(139,142)],fill=255)
    layer=Image.new("RGBA",(w,h),"#7c38d9")
    layer.putalpha(mask.resize((w,h),Image.Resampling.LANCZOS))
    base.alpha_composite(layer)
    base.convert("RGB").save(root/"alpha.png")
    next(s for s in doc["scenes"] if s["id"]=="alpha")["reference"]="alpha.png"
    doc["residual_regions"]=[{"id":"banner-art","scene":"second","box":[18,12,164,59],"purpose":"art"},
                             {"id":"near-text","scene":"first","box":[18,76,164,46],"purpose":"art"}]
    spec=write(root/"draft.json",doc)
    frozen=spec.read_bytes()
    reports=[]
    for i in ("one","two"):
        state=json.loads(run("trial",spec,root/i,"--graphic-fit"))
        fit=state["graphic_fit"]
        assert fit["decision"]=="improved",fit
        assert fit["final"]["first/native"]<fit["baseline"]["first/native"]
        assert fit["final"]["second/native"]<fit["baseline"]["second/native"]
        assert fit["final"]["busy/native"]==fit["baseline"]["busy/native"]
        trace={(r["scene"],r["intent"]):r for r in fit["residual_discovery"]}
        assert trace["first","decoration-group"]["proposed"]>=1,trace
        assert trace["second","intent-window"]["proposed"]>=1,trace
        assert trace["busy","decoration-group"]["proposed"]==0,trace
        kept=[g for t in fit["trials"] if t["decision"]=="accepted" for g in t["graphics"]]
        icons=[g for g in kept if g["scene"] in {"first","second"}]
        assert len(kept)==3 and len(icons)==2 and len({g["asset"] for g in icons})==1,kept
        assert all(g["live_text_preserved"] and g["alpha"]=="inferred" for g in kept)
        assert all(g["native_crop"]["after_changed_pixels"]==0 for g in icons)
        alpha=next(g for g in kept if g["scene"]=="alpha")
        assert alpha["native_crop"]["after_changed_pixels"]<alpha["native_crop"]["before_changed_pixels"],alpha
        assert any("live text" in reason for r in fit["residual_discovery"] if r["region"]=="near-text"
                   for reason in r["skipped"]),fit
        assert any("live text" in reason for r in fit["residual_discovery"] if r["region"]=="banner-art"
                   for reason in r["skipped"]),fit
        assert all((root/i/g["transparent_review"]).is_file() for g in kept)
        reports.append((state,kept))
    # Art bytes, placement, ranking, choice and metrics are stable without
    # comparing randomized temporary filenames of authored patches.
    assert reports[0][1]==reports[1][1]
    assert reports[0][0]["graphic_fit"]["final"]==reports[1][0]["graphic_fit"]["final"]
    assert spec.read_bytes()==frozen
    state,kept=reports[0]
    accepted=json.loads((root/state["graphic_fit"]["accepted_spec"]).read_text())
    record=next(g for g in kept if g["scene"]=="first")
    asset=accepted["assets"][record["asset"]]
    file=next(iter(asset["variants"].values()))["file"]
    matte=Image.open(root/file).convert("RGBA")
    assert max(matte.size)<=36 and matte.getchannel("A").getextrema()==(0,255)
    replacement=Image.new("RGBA",matte.size)
    fill=ImageDraw.Draw(replacement)
    fill.rectangle((3,3,matte.width-4,matte.height-4),fill="#ef227b")
    replacement.save(root/"replacement.png")
    asset["variants"]["test-swap"]={"file":"replacement.png"}
    rerun=json.loads(run("trial",write(root/"with-swap.json",accepted),root/"swap","--graphic-fit"))
    assert rerun["graphic_fit"]["decision"]=="unchanged" and rerun["graphic_fit"]["proposals"]==0,rerun
    scene=record["scene"]
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH",str(Path(sys.prefix)/".browsers"))
    with sync_playwright() as pw,pw.chromium.launch(executable_path=executable) as chrome:
        page=chrome.new_page(viewport={"width":390,"height":800},offline=True)
        # Browser geometry must protect live text spilling out of its box,
        # and slice paint even when the slice has no DOM children.
        from importlib.util import spec_from_file_location, module_from_spec
        script = Path(command[1]).with_name("residual_art.py")
        sys.path.insert(0,str(script.parent))
        module_spec = spec_from_file_location("residual_art_guard",script)
        guard = module_from_spec(module_spec)
        module_spec.loader.exec_module(guard)
        page.set_content("""<div data-kind="text" style="position:absolute;left:8px;top:2px;
          width:10px;white-space:pre;font:20px sans-serif">Paint outside the box</div>
          <div data-kind="slice" style="position:absolute;left:180px;top:60px;width:40px;
          height:30px;border:3px solid red"></div>
          <div data-kind="art" data-role="backdrop" style="position:absolute;inset:0"></div>""")
        _,protected = page.evaluate(guard.JS_WINDOWS)
        assert any(x0==8 and right>75 for x0,_,right,_ in protected),protected
        assert [180,60,226,96] in protected,protected
        assert [0,0,390,800] not in protected,protected
        page.goto((root/"swap"/"attempt-1"/"review.html").as_uri())
        page.locator("#scene").select_option(scene)
        frame=page.frame_locator("#frame")
        item=frame.locator('[data-layer="'+record["created_layer"]+'"]')
        item.wait_for()
        original=item.get_attribute("src")
        page.get_by_label("Paint order").select_option(record["created_layer"])
        for bg in ("black","white"):
            page.get_by_label("Matte",exact=True).select_option(bg)
            assert frame.locator("main").evaluate("n=>getComputedStyle(n).backgroundColor")=="rgba(0, 0, 0, 0)"
            want="rgb(0, 0, 0)" if bg=="black" else "rgb(255, 255, 255)"
            assert page.locator("#preview").evaluate("n=>getComputedStyle(n).backgroundColor")==want
        page.get_by_label(record["asset"]+" variant").select_option("test-swap")
        page.get_by_role("button",name="Swap in scene").click()
        swapped=item.get_attribute("src")
        assert original!=swapped
        page.get_by_role("button",name="Reset changes").click()
        page.get_by_label("Paint order").select_option("caption")
        page.get_by_label("Edit selected text").fill("EDITED LABEL")
        frame.get_by_text("EDITED LABEL",exact=True).wait_for()
    print("PASS:",state["graphic_fit"]["baseline"],"→",state["graphic_fit"]["final"])


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--kit",type=Path,required=True)
    p.add_argument("--browser",type=Path)
    p.add_argument("--keep",type=Path)
    args=p.parse_args()
    browser=str(args.browser.resolve()) if args.browser else None
    cli=[sys.executable,str(args.kit.resolve())]+(["--browser",browser] if browser else [])
    if args.keep:
        args.keep.mkdir()
        exercise(args.keep.resolve(),cli,browser)
    else:
        with tempfile.TemporaryDirectory() as work:
            exercise(Path(work),cli,browser)
