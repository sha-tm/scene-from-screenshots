"""One exact-looking baked starter, one independent repair, one rejected regression."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from PIL import Image,ImageDraw


def exercise(root,command):
    def write(name,data):
        path=root/name
        path.write_text(json.dumps(data),encoding="utf-8")
        return path

    def run(*a, reject=None):
        proc=subprocess.run([*command,*map(str,a)],cwd=root,text=True,capture_output=True,timeout=160)
        if reject:
            assert proc.returncode and reject in proc.stderr,(a,proc.stderr,proc.stdout)
        else:
            assert not proc.returncode,(a,proc.stderr,proc.stdout)
        return proc.stdout

    w,h=228,154
    card=[66,22,107,103]
    icon=[11,17,14,14]
    figure=[94,30,51,53]
    scenery=Image.new("RGB",(w,h),"#396e62")
    scenery.save(root/"scenery.png")
    portrait=Image.new("RGBA",(51,53))
    ImageDraw.Draw(portrait).ellipse((4,2,47,49),fill="#ed7035")
    portrait.save(root/"figure.png")
    (root/"theme.css").write_text(".panel{background:linear-gradient(180deg,#efce8c,#b4773e);border:4px solid #774c32}")
    truth={"version":1,"css":"theme.css","assets":{
        "setting":{"role":"background","variants":{"main":{"file":"scenery.png"}}},
        "figure":{"role":"art","variants":{"main":{"file":"figure.png"}}}},
        "scenes":[{"id":"scene","size":[w,h],"nodes":[
            {"id":"setting","kind":"art","asset":"setting","variant":"main","box":[0,0,w,h]},
            {"id":"shell","kind":"group","class":"panel","box":card,
             "children":[{"id":"caption","kind":"text","text":"LIVE","box":[12,72,78,22]}]},
            {"id":"portrait","kind":"art","asset":"figure","variant":"main","box":figure},
            {"id":"indicator","kind":"group","fill":"#7d3594","box":icon}]}]}
    run("build",write("truth.json",truth),"truth")
    reference=root/"reference original.png"
    shutil.copyfile(root/"truth/proof/scene--native-render.png",reference)
    def corners(box):
        x,y,a,b=box
        return [[x,y],[x+a-1,y],[x+a-1,y+b-1],[x,y+b-1]]
    plan={"reference":reference.name,"regions":[{"id":name,"mode":"underfill","points":corners(box)}
          for name,box in (("card",card),("indicator",icon))]}
    run("separate",write("plan.json",plan),"separated")
    owners=[{"id":name,"owner":node,"box":box} for name,node,box in
            (("panel","shell",card),("figure","portrait",figure),("indicator","indicator",icon))]
    fixed=deepcopy(truth)
    scene=fixed["scenes"][0]
    scene["nodes"][0].pop("variant")  # Same first-variant rule as the renderer.
    scene.update(reference=reference.name,separation={
        "setting":"setting","inferred_mask":"separated/inferred-mask.png",
        "receipt":"separated/separation.json","families":owners})
    fixed["assets"]["setting"]["variants"]["main"]["file"]="separated/setting.png"
    starter=deepcopy(fixed)
    old=starter["scenes"][0]
    old["separation"].pop("receipt")
    observed=Image.open(reference).convert("RGB")
    x,y,a,b=card
    observed.crop((x,y,x+a,y+b)).save(root/"baked panel.png")
    x,y,a,b=icon
    observed.paste(scenery.crop((x,y,x+a,y+b)),(x,y))
    observed.save(root/"baked setting.png")
    starter["assets"]["setting"]["variants"]["main"]["file"]="baked setting.png"
    starter["assets"]["baked-panel"]={"role":"art","variants":{"main":{"file":"baked panel.png"}}}
    old["nodes"][1]={"id":"shell","kind":"art","asset":"baked-panel","variant":"main","box":card}
    run("build",write("starter.json",starter),"starter")
    first=json.loads((root/"starter/proof.json").read_text())
    assert first["views"]["scene/native"]["changed_pixels"]==0 and first["ownership"]["scene"]["status"]=="rejected"
    by_owner={f["id"]:f for f in first["ownership"]["scene"]["families"]}
    assert by_owner["figure"]["removal_significant_pixels"]==0
    off_color=deepcopy(starter)
    off_color["scenes"][0]["nodes"][-1]["fill"]="#445566"
    run("build",write("low-score.json",off_color),"low-score")
    baseline = root/"low-score/proof.json"
    run("build",root/"starter.json","persistent","--baseline",baseline)
    score_only=json.loads((root/"persistent/proof.json").read_text())
    assert score_only["views"]["scene/native"]["changed_pixels"]==0 and score_only["delivery"]["status"]=="draft"
    assert json.loads(baseline.read_text())["views"]["scene/native"]["changed_pixels"]>0
    persisted=score_only["ownership_comparison"]
    assert persisted["baseline_sha256"]==sha256(baseline.read_bytes()).hexdigest()
    failed=next(row for row in persisted["findings"] if row["family"]=="figure")
    assert failed["before"]==failed["after"]==by_owner["figure"]["findings"]
    assert (root/"low-score"/failed["before_evidence"]).is_file()
    assert (root/"persistent"/failed["after_evidence"]).is_file()

    run("build",write("repair.json",fixed),"repair","--baseline",root/"starter/proof.json")
    repaired=json.loads((root/"repair/proof.json").read_text())
    assert repaired["views"]["scene/native"]["changed_pixels"]==0
    own=repaired["ownership"]["scene"]
    assessed=next(row for row in repaired["ownership_comparison"]["findings"] if row["family"]=="figure")
    assert assessed["before"]==failed["before"] and assessed["after"]==[]
    assert own["status"]=="review-required" and repaired["delivery"]["status"]=="draft"
    assert all(f["removal_significant_pixels"]>0 for f in own["families"])
    assert any(f.get("panel_only") for f in own["families"])
    shipped=json.loads((root/"repair"/own["preparation_receipt"]).read_text())
    assert shipped["preparation"]["plan"]==plan
    assert json.loads((root/"repair"/repaired["source_spec"]).read_text())==fixed

    mismatch=deepcopy(starter)
    mismatch["scenes"][0]["separation"]["receipt"]="separated/separation.json"
    run("build",write("mismatched.json",mismatch),"mismatched",reject="Separation receipt does not match")
    assert not (root/"mismatched").exists()
    with Image.open(root/"separated/setting.png") as original:
        transparent=original.convert("RGBA")
    r,g,b,_=transparent.getpixel((1,1))
    transparent.putpixel((1,1),(r,g,b,127))
    transparent.save(root/"different alpha.png")
    alpha=deepcopy(fixed)
    alpha["assets"]["setting"]["variants"]["main"]["file"]="different alpha.png"
    run("build",write("different-alpha.json",alpha),"different-alpha",reject="Separation receipt does not match")
    assert not (root/"different-alpha").exists()
    without_plan=deepcopy(shipped)
    without_plan["preparation"]["plan"]={}
    write("empty-plan-receipt.json",without_plan)
    empty=deepcopy(fixed)
    empty["scenes"][0]["separation"]["receipt"]="empty-plan-receipt.json"
    run("build",write("empty-plan.json",empty),"empty-plan",reject="missing its preparation plan")
    assert not (root/"empty-plan").exists()
    regression=deepcopy(fixed)
    regression["scenes"][0]["nodes"][-1]["fill"]="#445566"
    run("build",write("regression.json",regression),"regression","--baseline",root/"repair/proof.json",
        reject="Regression in scene/native")
    assert not (root/"regression").exists()

    run("archive","repair","review.zip","--draft")
    with zipfile.ZipFile(root/"review.zip") as z:
        assert {repaired["source_spec"],own["preparation_receipt"],"REVIEW-STATUS.txt"} <= set(z.namelist())
    print("Baked exact starter rejected; independent shell repair kept at 0 changed pixels; false receipt and worse pixels rejected.")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--kit",type=Path,required=True)
    p.add_argument("--browser",type=Path)
    args=p.parse_args()
    command=[sys.executable,str(args.kit.resolve())]+(["--browser",str(args.browser.resolve())] if args.browser else [])
    with tempfile.TemporaryDirectory() as work:
        exercise(Path(work),command)
