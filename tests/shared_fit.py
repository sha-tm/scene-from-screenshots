"""Public installed CLI tests for shared geometry, proof, and no-op retention."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def exercise(root, command):
    def run(*parts, expect=None):
        out = subprocess.run([*command,*map(str,parts)], capture_output=True, text=True, timeout=160)
        if expect:
            assert out.returncode and expect in out.stderr, (parts,out.stderr)
        else:
            assert out.returncode == 0, (parts,out.stdout,out.stderr)
        return out.stdout

    def authored():
        data = {"version":1,"scenes":[]}
        for j, scene in enumerate(("wide","narrow")):
            data["scenes"].append({"id":scene,"size":[220-j*40,160],"background":"#181c24",
                "nodes":[{"id":"fixture","box":[9,10,8,121],"fill":"#657384"},
                         *[{"id":f"card-{index+1}","box":[28+j*4+index*55,30+j*7,47,37],
                            "fill":"#fd9b61"} for index in range(2)]]})
        return data

    def bind_refs(truth, group, title):
        file = write(root/(title+"-truth.json"), truth)
        out = root/(title+"-truth")
        run("build",file,out)
        for scene in truth["scenes"]:
            scene["reference"] = title+"-"+scene["id"]+".png"
            shutil.copyfile(out/"proof"/(scene["id"]+"--native-render.png"), root/scene["reference"])
        truth["fit_groups"] = [group]

    truth = authored()
    active = [{"scene":s["id"],"layer":f"card-{i+1}","column":i}
              for s in truth["scenes"] for i in range(2)]
    bind_refs(truth,{"id":"shared-cards","shared":["width","height","gap_x"],"instances":active},"shape")
    draft = deepcopy(truth)
    for scene, offset in zip(draft["scenes"],(2,-1)):
        for i, card in enumerate(scene["nodes"][1:]):
            x,y,w,h = card["box"]
            card["box"] = [x-offset+i*2,y,w-3,h-2]
    source = write(root/"shape.json",draft)
    original = source.read_bytes()
    session = root/"shape"
    output = json.loads(run("trial",source,session,"--shared-fit"))
    match = output["shared_fit"]
    assert match["decision"] == "improved", match
    assert match["groups"][0]["shared"] == {"width":3,"height":2,"gap_x":-2}, match
    assert match["groups"][0]["anchors"] == {"wide":[2,0],"narrow":[-1,0]}, match
    assert match["groups"][0]["unrelated_changed_pixels"] == 0
    assert all(v==0 for v in match["final"].values()), match
    assert source.read_bytes() == original
    accepted = root/match["accepted_spec"]
    assert read(accepted)==truth
    assert (session/output["accepted"]["preview"]).is_file()
    noop = json.loads(run("trial",accepted,root/"exact","--shared-fit"))
    assert noop["shared_fit"]["decision"]=="unchanged" and len(noop["attempts"])==1
    assert noop["shared_fit"]["groups"][0]["reason"]=="Already exact at native sizes"
    run("trial",source,session,"--shared-fit",expect="new or empty session")

    # An authored shared component has no direct children in either scene.
    # Its inset must be mutated once in the component definition, not per instance.
    inset = authored()
    inset["components"] = {"card":{"slots":{"label":"First"},"nodes":[
        {"id":"caption","box":[15,10,28,20],"kind":"text","text":"$label","fill":"#343844"}]}}
    for scene in inset["scenes"]:
        for node in scene["nodes"][1:]:
            node.update(component="card",slots={"label":"One" if node["id"]=="card-1" else "Two"})
    bind_refs(inset,{"id":"captions","shared":["inset_x","inset_y"],"instances":[
        {**m,"inset":"caption"} for m in active]},"inset")
    draft = deepcopy(inset)
    draft["components"]["card"]["nodes"][0]["box"][:2] = [13,11]
    source = write(root/"inset.json",draft)
    output = json.loads(run("trial",source,root/"insets","--shared-fit"))
    info = output["shared_fit"]
    assert info["groups"][0]["shared"]=={"inset_x":2,"inset_y":-1}, info
    assert all(v==0 for v in info["final"].values()), info
    assert read(root/info["accepted_spec"])==inset

    # An exact narrow view vetoes a shared resize that only benefits wide.
    blocked = deepcopy(truth)
    blocked["fit_groups"][0]["shared"] = ["width"]
    for node in blocked["scenes"][0]["nodes"][1:]:
        node["box"][2] -= 2
    source = write(root/"regression.json",blocked)
    out = json.loads(run("trial",source,root/"veto","--shared-fit"))
    assert out["shared_fit"]["decision"]=="unchanged", out
    assert out["shared_fit"]["baseline"]==out["shared_fit"]["final"]

    invalid=deepcopy(truth)
    invalid["fit_groups"][0]["instances"].append(invalid["fit_groups"][0]["instances"][0])
    run("trial",write(root/"invalid.json",invalid),root/"invalid","--shared-fit",expect="Overlapping")
    print("PASS: coupled shared geometry, shared scoped inset, preserve original, no-op, sibling view veto")


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--kit", type=Path, default=Path(__file__).resolve().parents[1] /
                   "skills/scene-from-screenshots/scripts/kit.py")
    p.add_argument("--browser", type=Path)
    p.add_argument("--keep", type=Path)
    args=p.parse_args()
    command=[sys.executable,str(args.kit.resolve())]+(["--browser",str(args.browser.resolve())] if args.browser else [])
    if args.keep:
        args.keep.mkdir()
        exercise(args.keep.resolve(),command)
    else:
        with tempfile.TemporaryDirectory() as work:
            exercise(Path(work),command)
