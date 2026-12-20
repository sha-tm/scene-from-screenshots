"""Installed browser typography: real face/weight, wrapped text, fallback, no-op."""
import argparse
import base64
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from PIL import Image, ImageChops, ImageDraw


def exercise(root, command):
    sys.path.insert(0,str(Path(command[1]).parent))
    from type_fit import ink_coverage
    from geometry import error

    # Compare weight independently: an aligned thin mark can win RGB over a
    # shifted heavy mark while being the worse rendition of stroke coverage.
    flat=Image.new("RGB",(80,52),"white")
    ref,shifted,thin=[flat.copy() for i in range(3)]
    for image,rect in ((ref,(21,23,37,29)),(shifted,(42,23,58,29)),(thin,(21,23,37,25))):
        ImageDraw.Draw(image).rectangle(rect,fill="black")
    assert error(ImageChops.difference(ref,thin)) < error(ImageChops.difference(ref,shifted))
    ink=ink_coverage(ref,shifted,thin,flat,(19,21,60,31))
    assert ink["status"]=="verified" and ink["before_error_ratio"]==0 and ink["after_error_ratio"]>0
    ImageDraw.Draw(flat).rectangle((27,22,29,25),fill="#778899")
    assert ink_coverage(ref,shifted,thin,flat,(19,21,60,31))["status"]=="unverified"

    def run(*parts, expect=None):
        proc=subprocess.run([*command,*map(str,parts)],capture_output=True,text=True,timeout=200)
        if expect:
            assert proc.returncode and expect in proc.stderr, (parts,proc.stderr)
        else:
            assert not proc.returncode,(parts,proc.stdout,proc.stderr)
        return proc.stdout

    def write(path,data):
        path.write_text(json.dumps(data),encoding="utf-8")
        return path

    fixtures=Path(__file__).with_name("fixtures")
    fonts={}
    for key,weight,license in (("dejavu-normal",400,"dejavu-core"),("open-bold",700,"open-sans"),
                               ("open-regular",400,"open-sans")):
        filename=key+".woff"
        licensefile=license+"-license.txt"
        (root/filename).write_bytes(base64.b64decode((fixtures/("type-"+filename+".b64")).read_bytes()))
        shutil.copyfile(fixtures/("type-"+licensefile),root/licensefile)
        fonts[key]={"file":filename,"weight":weight,"license":licensefile}
    (root/"theme.css").write_text(".label {font-size:26px;line-height:30px;color:#ebf4ff}")
    truth={"version":1,"fonts":fonts,"css":"theme.css","scenes":[]}
    for i,scene in enumerate(("wide","narrow")):
        truth["scenes"].append({"id":scene,"size":[280-i*60,128],"background":"#233143","nodes":[
            {"id":"decor","box":[6,8,7,90],"fill":"#65738c"},
            {"id":"caption","kind":"text","role":"ui","class":"label",
             "box":[61,20,175 if i==0 else 155,82],"text":"TYPE CHECK" if i==0 else "TYPE\nCHECK",
             "font":"open-bold","typography":{"size":27,"x":3,"y":2}}]})
    run("build",write(root/"truth.json",truth),root/"truth")
    members=[{"scene":s["id"],"layer":"caption"} for s in truth["scenes"]]
    for s in truth["scenes"]:
        s["reference"]=s["id"]+".png"
        shutil.copyfile(root/"truth/proof"/(s["id"]+"--native-render.png"),root/s["reference"])
    truth["type_groups"]=[{"id":"caption","instances":members,"fonts":["open-regular","open-bold","dejavu-normal"]}]
    draft=deepcopy(truth)
    for s in draft["scenes"]:
        target=s["nodes"][1]
        target["font"]="dejavu-normal"
        del target["typography"]
    src=write(root/"draft.json",draft)
    original=src.read_bytes()
    session=root/"fit"
    report=json.loads(run("trial",src,session,"--type-fit"))
    fit=report["type_fit"]
    assert fit["decision"]=="improved",fit
    trial=fit["groups"][0]
    assert trial["face"]=="open-bold" and trial["weight"]==700,trial
    assert trial["shift_px"]==[3,2],trial
    assert trial["unrelated_changed_pixels"]==0 and trial["font_fallback_rejections"]>0
    assert all(value==0 for value in fit["final"].values()),fit
    result=json.loads((root/fit["accepted_spec"]).read_text())
    for a,b in zip(result["scenes"],truth["scenes"]):
        assert a["nodes"]==b["nodes"],(a,b)
    assert src.read_bytes()==original
    assert (session/report["accepted"]["preview"]).is_file()
    no=json.loads(run("trial",root/fit["accepted_spec"],root/"exact","--type-fit"))
    assert no["type_fit"]["decision"]=="unchanged" and no["type_fit"]["groups"][0]["reason"]=="Already exact"

    # On a second independent reference, leave artwork out of the authored
    # input; the graphics stage must still see the label wrapper after fitting.
    no_mark=deepcopy(draft)
    no_mark["scenes"]=no_mark["scenes"][:1]
    no_mark["type_groups"][0]["instances"]=members[:1]
    truth_image=Image.open(root/"wide.png").convert("RGB")
    icon=Image.new("RGBA",(22,22))
    draw=ImageDraw.Draw(icon)
    draw.ellipse((1,1,20,20),outline="#ebf4ff",width=2)
    draw.line((5,11,16,11),fill="#ebf4ff",width=2)
    truth_image.paste(icon,(30,25),icon)
    truth_image.save(root/"wide-with-icon.png")
    no_mark["scenes"][0]["reference"]="wide-with-icon.png"
    out=json.loads(run("trial",write(root/"both.json",no_mark),root/"both","--type-fit","--graphic-fit"))
    assert out["typography"]["type_fit"]["decision"]=="improved",out
    assert out["graphics"]["graphic_fit"]["decision"]=="improved",out
    assert out["accepted"]["preview"].startswith("graphics/"),out
    # Both signs start from authored fractional CSS, not hardcoded zero.
    (root/"theme.css").write_text((root/"theme.css").read_text()+
        ".track {letter-spacing:.25px;word-spacing:.5px}")
    spacing=deepcopy(truth)
    spacing["type_groups"]=[]
    for i,scene in enumerate(spacing["scenes"]):
        scene["size"]=[300-i*20,128]
        scene.pop("reference")
        label=scene["nodes"][1]
        label["class"]="label track"
        label.update(box=[44,20,225,82],text="TYPE CHECK NOW")
        label["typography"]={"size":27,"x":3,"y":2,"tracking":[.5,0][i],"word_spacing":[-.5,1.5][i]}
        spacing["type_groups"].append({"id":scene["id"],"instances":[members[i]],"fonts":[]})
    run("build",write(root/"spacing-truth.json",spacing),root/"spacing-truth")
    spacing_draft=deepcopy(spacing)
    for scene in spacing_draft["scenes"]:
        scene["reference"]="spacing-"+scene["id"]+".png"
        shutil.copyfile(root/"spacing-truth/proof"/(scene["id"]+"--native-render.png"),root/scene["reference"])
        scene["nodes"][1]["typography"]={"size":27}
    spacing_fit=json.loads(run("trial",write(root/"spacing.json",spacing_draft),root/"spacing","--type-fit"))["type_fit"]
    assert spacing_fit["decision"]=="improved" and all(v < .1*spacing_fit['baseline'][view] for view,v in spacing_fit['final'].items()),spacing_fit
    for i,g in enumerate(spacing_fit["groups"]):
        assert g["tracking_delta_px"]==[.25,-.25][i] and g["word_spacing_delta_px"]*[-1,1][i]>0,g
        # Renderer phases can differ across platforms; validate bounded,
        # material native ink improvement without unique CSS parameters.
        scope=g['target_regions'][f"{g['id']}/native"]
        assert scope['after_changed_pixels']<=.1*scope['before_changed_pixels'] and any(g['shift_px']),g
    # Position may still improve a short, single word, but tracking/gap
    # are not inferred from that underdetermined string.
    short=deepcopy(spacing_draft)
    short["scenes"]=short["scenes"][:1]
    short["type_groups"]=short["type_groups"][:1]
    short["scenes"][0].pop("reference")
    short["scenes"][0]["nodes"][1].update(text="T",typography={"size":27,"x":2,"y":1})
    run("build",write(root/"short-truth.json",short),root/"short-truth")
    short["scenes"][0]["reference"]="short.png"
    short["scenes"][0]["nodes"][1]["typography"]={"size":27}
    shutil.copyfile(root/"short-truth/proof/wide--native-render.png",root/"short.png")
    short_result=json.loads(run("trial",write(root/"short.json",short),root/"short","--type-fit"))["type_fit"]
    sr=short_result["groups"][0]
    assert not sr["tracking_tested"] and not sr["word_spacing_tested"],sr
    assert sr["decision"]=="accepted" and any(sr["shift_px"]) and sr["target_regions"]["wide/native"]["after_changed_pixels"]==0,sr
    print("PASS: genuine face/weight, signed fractional tracking and word gap, single-glyph positioning, wrap, ink, type before graphics")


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
