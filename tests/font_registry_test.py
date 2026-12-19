"""Registry candidates are licensed, pinned, and checked by the actual offline renderer."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def exercise(root, kit, browser):
    skill=root/"skill"
    shutil.copytree(kit.resolve().parent.parent,skill,ignore=shutil.ignore_patterns(
        ".venv",".browsers","__pycache__"))
    entry=skill/"scripts"/"kit.py"
    sys.path.insert(0,str(entry.parent))
    from font_registry import identity,metadata
    registry=skill/"references"/"font-registry.json"
    real=json.loads(registry.read_text(encoding="utf-8"))
    assert [r["rank"] for r in real["body_popular"]]==list(range(1,21))
    assert next(f for f in real["faces"] if f["family"]=="Google Sans")["license"]=="OFL-1.1"
    fixture=Path(__file__).with_name("fixtures")
    cache=root/"cache"
    cache.mkdir()
    font=cache/"test-open-bold.woff"
    font.write_bytes(base64.b64decode((fixture/"type-open-bold.woff.b64").read_bytes()))
    license=cache/"test-open-bold-license.txt"
    license.write_bytes((fixture/"type-open-sans-license.txt").read_bytes())
    m=metadata(font.read_bytes())
    assert identity(m,m["family"],700,5,"TYPE CHECK NOW",m["postscript"])
    assert not identity(m,"Arial",700,5,"TYPE CHECK NOW")
    assert not identity(m,m["family"],700,5,"TYPE CHECK NOW 🐼")
    record={"id":"test-open-bold","family":m["family"],"weight":700,"axes":{},"width":5,
            "upstream":"https://github.com/googlefonts/opensans","license":"Apache-2.0",
            "redistributable":True,"license_sha256":sha(license.read_bytes()),"postscript":m["postscript"],
            "stage":{"format":"woff","sha256":sha(font.read_bytes()),"changed_tables":[],
                     "chromium_verification":{"status":"pixel-identical"}}}
    local=dict(real,faces=[record])
    registry.write_text(json.dumps(local),encoding="utf-8")
    cli=[sys.executable,str(entry)]+(["--browser",str(browser.resolve())] if browser else [])

    def run(*cmd,ok=True):
        proc=subprocess.run([*cli,*map(str,cmd)],capture_output=True,text=True,timeout=200)
        assert bool(proc.returncode)!=bool(ok),(cmd,proc.stdout,proc.stderr)
        return proc.stdout or proc.stderr

    def write(name,data):
        path=root/name
        path.write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8")
        return path

    lookup=json.loads(run("fonts",m["family"],"--weight",700,"--text","TYPE CHECK NOW","--cache",cache))
    assert lookup["portable"][0]["portable_ready"],lookup
    # Do not let host system-ui choose a different wrap before the type
    # pass. This fixture tests identity; dedicated typography/clip tests
    # exercise both narrow text and intentional clipping.
    draft_font=root/"draft-dejavu.woff"
    draft_font.write_bytes(base64.b64decode((fixture/"type-dejavu-normal.woff.b64").read_bytes()))
    draft_license=root/"draft-dejavu-license.txt"
    draft_license.write_bytes((fixture/"type-dejavu-core-license.txt").read_bytes())
    truth={"version":1,"fonts":{"ground":{"file":"cache/"+font.name,"license":"cache/"+license.name,
           "weight":700,"postscript":m["postscript"],"sha256":sha(font.read_bytes())}},
           "scenes":[{"id":"scene","size":[440,142],"background":"#ffffff","nodes":[
               {"id":"label","kind":"text","box":[32,31,370,76],"font":"ground",
                "text":"TYPE CHECK NOW","typography":{"size":27,"leading":38}}]}]}
    run("build",write("truth.json",truth),root/"truth")
    # Matching family aliases or custom-face status alone cannot spoof PS identity.
    truth["fonts"]["ground"]["postscript"]="Pretend-System-Face"
    assert "Bundled font did not cover" in run("build",write("spoof.json",truth),root/"spoof",ok=False)
    draft=truth
    draft["fonts"]={"draft-dejavu":{"file":draft_font.name,"license":draft_license.name,"weight":400}}
    draft["scenes"][0]["nodes"][0]["font"]="draft-dejavu"
    draft["scenes"][0]["reference"]="scene.png"
    shutil.copyfile(root/"truth/proof/scene--native-render.png",root/"scene.png")
    draft["type_groups"]=[{"id":"text","instances":[{"scene":"scene","layer":"label"}],"fonts":[],
                          "font_lookup":{"family":m["family"],"weight":700}}]
    spec=write("draft.json",draft)
    state=json.loads(run("trial",spec,root/"fitted","--type-fit","--font-cache",cache))
    assert state["type_fit"]["baseline"]["scene/native"]>0,state
    assert state["type_fit"]["final"]["scene/native"]==0,state
    assert state["type_fit"]["groups"][0]["face"]=="test-open-bold",state
    assert state["font_lookup"][0]["portable"][0]["status"]=="exact-family",state
    font.write_bytes(font.read_bytes()+b"\x00")
    assert "checksum mismatch" in run("fonts",m["family"],"--weight",700,"--cache",cache,ok=False)
    print("PASS: fixed popularity, physical identity, pinned cache, offline exact trial, corruption fails closed")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--kit",type=Path,required=True)
    p.add_argument("--browser",type=Path)
    args=p.parse_args()
    with tempfile.TemporaryDirectory() as work:
        exercise(Path(work),args.kit,args.browser)
