"""Contract and browser tests through the public CLI and offline review page."""
import argparse
import base64
import copy
from contextlib import nullcontext
import io
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

from PIL import Image, ImageChops, ImageDraw
from playwright.sync_api import sync_playwright, expect

KIT = Path(__file__).resolve().parents[1] / "skills/scene-from-screenshots/scripts/kit.py"


def art(size, variant, dest):
    im = Image.new("RGBA", (size, size))
    d = ImageDraw.Draw(im)
    d.polygon([(size//2, 1), (size-2, size//2), (size//2, size-2), (1, size//2)],
              fill=variant, outline="#fff4d0", width=2)
    d.ellipse((size*.36,size*.36,size*.64,size*.64), fill="#171526")
    im.save(dest)


def project(path, font=None, license_file=None):
    path.mkdir()
    frame = Image.new("RGBA", (32, 32))
    d = ImageDraw.Draw(frame)
    d.rounded_rectangle((0,0,31,31),radius=8,outline="#e7c477",width=3,fill="#302949")
    frame.save(path / "frame.png")
    art(64, "#e5ba67", path / "gold.png")
    art(64, "#87dccc", path / "mint.png")
    board = Image.new("RGB", (580, 306), "#151326")
    draw = ImageDraw.Draw(board)
    for i in range(34):
        x, y = (73*i+28)%580, (39*i+12)%306
        draw.ellipse((x,y,x+1,y+1),fill="#665c83")
    board.save(path / "backdrop.png")
    reference = board.copy()
    d = ImageDraw.Draw(reference)
    d.rounded_rectangle((28,32,552,274), radius=13, fill="#302949", outline="#e7c477", width=3)
    d.text((57,57), "ORBITAL SUPPLY", fill="#fff4d0")
    d.text((57,142), "Flight reserve", fill="#fff4d0")
    with Image.open(path / "gold.png") as icon:
        reference.paste(icon,(415,124),icon)
    reference.save(path / "reference.png")
    Image.new("RGB", (32,24), "#224477").save(path / "exact.png")
    (path / "theme.css").write_text("""
.title { font-size: 32px; font-weight: 700; color:#fff4d0; letter-spacing: .03em }
.kicker { color:#b8a9d8; font-size:12px; letter-spacing:.14em }
.label { color:#fff4d0; font-size:24px; font-weight:650 }
.details { color:#cbbfe3; font-size:15px; line-height:1.55 }
.claim { border:0; border-radius:8px; background:#e5ba67; color:#151326; font-weight:700 }
.promo { display:grid; grid-template-columns: minmax(0,1.4fr) minmax(0,1fr);
  gap:20px; padding:24px; color:#f4faff }
.promo-copy { padding:18px; display:grid; gap:12px; align-content:center }
.promo-copy .title { color:#ebeaff }
.promo-art { display:grid; place-items:center; min-height:200px; border-radius:16px;
  background:radial-gradient(ellipse at 60% 40%,#4c6875,#243047 65%,#21283e) }
.promo-art img { width:80px }
.exact-overlay { height:24px }
@media(max-width:500px) { .promo { grid-template-columns:1fr; padding:12px } }
""", encoding="utf-8")
    badge = {"id":"badge","kind":"art","asset":"badge","variant":"gold","box":[387,92,64,64],"alt":"Reserve badge"}
    text = {"id":"label","kind":"text","class":"label","text":"$label","box":[20,91,245,34]}
    data = {"version":1,"title":"Orbital Supply · web kit","css":"theme.css",
      "notes":["Synthetic example, drawn for this review. The product promo is a layout-only demonstration."],
      "assets":{
          "frame":{"role":"frame","variants":{"gold":{"file":"frame.png"}}},
          "space":{"role":"backdrop","variants":{"stars":{"file":"backdrop.png"}}},
          "badge":{"role":"icon","notes":"One ID drives the small, large and nested badges.",
                   "variants":{"gold":{"file":"gold.png"},"mint":{"file":"mint.png"}}},
          "reference-detail":{"role":"carve-out example","variants":{
              "original":{"file":"reference.png","crop":[415,124,64,64],
                "polygon":[[32,1],[62,32],[32,62],[1,32]]}}}},
      "components":{"reward-card":{"slots":{"label":"Flight reserve"},"nodes":[
          badge,text,{"id":"small","kind":"art","asset":"badge","box":[20,13,22,22],"alt":""}]}},
      "scenes":[
        {"id":"cargo","title":"Cargo terminal / fixed stage","size":[580,306],"reference":"reference.png",
         "nodes":[{"id":"space","kind":"art","asset":"space","role":"backdrop","box":[0,0,580,306]},
          {"id":"chrome","kind":"slice","role":"ui","asset":"frame","insets":[8,8,8,8],"fill_center":True,
           "box":[28,32,524,242],"children":[
             {"id":"reward","component":"reward-card","box":[0,0,500,224]},
             {"id":"heading","kind":"text","tag":"h1","class":"title","text":"ORBITAL SUPPLY","box":[47,14,390,48]},
             {"id":"status","kind":"text","class":"details","text":"Cargo bay 03 · 18 units ready","box":[20,132,340,36]},
             {"id":"claim","kind":"button","class":"claim","text":"Claim reserve","box":[20,174,155,37]}]}]},
        {"id":"promo","title":"Supply console / responsive hero","size":[580,306],"layout":"responsive","background":"#1c2035",
         "nodes":[{"id":"hero","class":"promo","children":[
          {"id":"copy","class":"promo-copy","children":[
           {"id":"tag","kind":"text","class":"kicker","text":"FIELD EQUIPMENT"},
           {"id":"heading","kind":"text","class":"title","tag":"h1","text":"Keep your squad supplied."},
           {"id":"tagline","kind":"text","class":"details","text":"A small reserve. A longer flight."},
           {"id":"cta","kind":"button","class":"claim","text":"View the kit"}]},
          {"id":"art","class":"promo-art","children":[{"id":"badge","kind":"art","asset":"badge","alt":"Reserve badge"}]}]}]},
        {"id":"exact","title":"Exactness control","size":[32,24],"background":"#224477","reference":"exact.png","nodes":[
            {"id":"underlay","fill":"#d34c55","box":[0,0,32,24]},
            {"id":"overlay","kind":"text","class":"exact-overlay","text":"","fill":"#224477"}]}
      ]}
    if font:
        import shutil
        shutil.copyfile(font, path / ("label"+font.suffix))
        shutil.copyfile(license_file, path / "OFL.txt")
        data["fonts"] = {"test-label":{"file":("label"+font.suffix),"license":"OFL.txt","weight":700}}
        data["scenes"][0]["nodes"][1]["children"][1]["font"] = "test-label"
    return data


def write(path, data):
    path.write_text(json.dumps(data),encoding="utf-8")


def loop(root, browser, font, license_file):
    src = root / "input"
    spec = src / "scene.json"
    data = project(src, font, license_file)
    write(spec,data)
    python = [sys.executable,str(KIT)] + (["--browser",browser] if browser else [])
    kit, next_kit = root / "kit",root / "second"

    def run(*parts, expect_error=None):
        out = subprocess.run([*python, *map(str,parts)], capture_output=True, text=True, timeout=100)
        if expect_error:
            assert out.returncode and expect_error in out.stderr, (parts,out.stderr)
        else:
            assert out.returncode == 0, (parts,out.stdout,out.stderr)
        return out

    run("doctor")
    run("build",spec,kit)
    run("build",spec,next_kit,"--baseline",kit/"proof.json")
    proof = json.loads((kit/"proof.json").read_text())
    assert proof["views"]["exact/native"]["pixel_perfect"]
    truth = {"version":1,"scenes":[{"id":"fit","size":[180,120],"background":"#1c2035",
        "nodes":[{"id":"neighbor","box":[125,20,20,25],"fill":"#89abfe"},
                 {"id":"badge-group","box":[36,32,28,30],"children":[
                      {"id":"body","box":[0,0,27,17],"fill":"#fff4d0"},
                      {"id":"edge","box":[0,15,12,10],"fill":"#e5ba67"}]}]}]}
    truth_spec = src / "fit-truth.json"
    write(truth_spec, truth)
    run("build", truth_spec, root/"fit-truth")
    import shutil
    shutil.copyfile(root/"fit-truth/proof/fit--native-render.png",src/"fit-reference.png")
    truth["scenes"][0]["reference"] = "fit-reference.png"
    write(truth_spec, truth)
    shifted = copy.deepcopy(truth)
    shifted["scenes"][0]["nodes"][1]["box"][:2] = [67,25]
    shifted_path, fitted_path = src/"fit-shifted.json",src/"fit-output.json"
    write(shifted_path,shifted)
    r = json.loads(run("fit",shifted_path,fitted_path,"--scene","fit","--layer","badge-group").stdout)
    assert r["decision"] == "improved" and r["offset"] == [-31,7], r
    assert r["unrelated_changed_pixels"] == 0 and r["reference_views"]["fit/native"]["after"] == 0
    assert json.loads(fitted_path.read_text()) == truth
    out = src/"fit-no-op.json"
    exact = json.loads(run("fit",truth_spec,out,"--scene","fit","--layer","badge-group").stdout)
    assert exact["decision"] == "unchanged" and not out.exists()

    # The moving badge is partly hidden initially. Its newly visible body is
    # outside the old visible crop translated by the winning offset.
    truth["scenes"][0]["nodes"].append(
        {"id":"occluder","box":[40,30,12,30],"fill":"#7f192c"})
    truth["scenes"][0].pop("reference")
    write(truth_spec, truth)
    run("build",truth_spec,root/"occluded-truth")
    shutil.copyfile(root/"occluded-truth/proof/fit--native-render.png",src/"occluded-reference.png")
    truth["scenes"][0]["reference"] = "occluded-reference.png"
    write(truth_spec, truth)
    exposed = copy.deepcopy(truth)
    exposed["scenes"][0]["nodes"][1]["box"][:2] = [44,32]
    exposed_path, auto_out = src/"occluded-start.json",src/"occluded-fitted.json"
    write(exposed_path, exposed)
    before_bytes = exposed_path.read_bytes()
    session = root/"fitting-trial"
    a = json.loads(run("trial",exposed_path,session).stdout)
    assert a["attempts"][-1]["decision"] == "accepted", a
    r = json.loads(run("fit",exposed_path,auto_out).stdout)
    assert r["decision"] == "improved" and r["offset"] == [-8,0] and r["layer"] == "badge-group", r
    assert r["unrelated_changed_pixels"] == 0 and r["reference_views"]["fit/native"]["after"] == 0
    assert exposed_path.read_bytes() == before_bytes and json.loads(auto_out.read_text()) == truth
    b = json.loads(run("trial",auto_out,session).stdout)
    assert b["attempts"][-1]["decision"] == "accepted", b
    c = json.loads(run("trial",auto_out,session).stdout)
    assert c["attempts"][-1]["decision"] == "unchanged" and c["accepted"] == b["accepted"], c
    autonomous = root/"autonomous-trial"
    d = json.loads(run("trial",exposed_path,autonomous,"--auto-fit").stdout)
    assert d["automatic_fit"]["stop"] == "Exact reference match", d
    assert len(d["attempts"]) == 2 and d["attempts"][-1]["decision"] == "accepted", d
    assert (autonomous/d["accepted"]["preview"]).is_file()
    assert json.loads((src/d["automatic_fit"]["accepted_spec"]).read_text()) == truth
    run("trial",exposed_path,autonomous,"--auto-fit",expect_error="Choose a new or empty session")

    assert not proof["views"]["cargo/native"]["pixel_perfect"]
    assert proof["views"]["cargo/native"]["swaps"]["badge"] == {"variants":2,"placements":2}
    assert not proof["views"]["promo/reflow-390"]["has_reference"]
    if font:
        assert proof["views"]["cargo/native"]["fonts"]["chrome/heading"][0]["isCustomFont"]
    assert (kit/"manifest.json").read_bytes() == (next_kit/"manifest.json").read_bytes()
    assert (kit/"proof.json").read_bytes() == (next_kit/"proof.json").read_bytes()
    assert (kit/"index.html").read_bytes() == (next_kit/"index.html").read_bytes()
    assert Image.open(kit/"assets/reference-detail--original.png").getpixel((0,0))[3] == 0
    (kit/"assets/private-backup.txt").write_text("extra-not-for-delivery")
    run("preview",kit,root/"review.html")
    assert "private-backup.txt" not in (root/"review.html").read_text()
    assert "ZXh0cmEtbm90LWZvci1kZWxpdmVyeQ==" not in (root/"review.html").read_text()
    run("archive",kit,root/"kit.zip","--draft")
    run("archive",next_kit,root/"second.zip","--draft")
    assert (root/"kit.zip").read_bytes() == (root/"second.zip").read_bytes()
    with zipfile.ZipFile(root/"kit.zip") as packed:
        assert packed.testzip() is None
        assert "assets/private-backup.txt" not in packed.namelist()
        assert {"index.html","manifest.json","proof.json","scenes/cargo.html","assets/badge--gold.png"} <= set(packed.namelist())
    for name, error, mutate in [
        ("reference-copy","Reference cannot be shipped",lambda d: d["assets"]["space"]["variants"]["stars"].update(file="reference.png")),
        ("traversal","Missing or unsupported",lambda d: d["assets"]["space"]["variants"]["stars"].update(file="../kit/proof/cargo--native-reference.png")),
        ("ambiguous-id","Invalid ID",lambda d: d["assets"].update({"a--b":d["assets"]["badge"]})),
        ("reserved-view","Reserved view ID",lambda d: d["scenes"][1].update(views=[{"id":"native"}])),
        ("bad-slice","Slice insets exceed",lambda d: d["scenes"][0]["nodes"][1].update(insets=[16,16,16,16])),
        ("regression","Regression in exact/native",lambda d: d["scenes"][2]["nodes"][1].update(fill="#224478"))
    ]:
        invalid = copy.deepcopy(data)
        mutate(invalid)
        write(src/(name+".json"),invalid)
        run("build",src/(name+".json"),root/name,"--baseline",kit/"proof.json",expect_error=error)
        assert not (root/name).exists()
    different = {**proof, "platform": "other-os"}
    write(root/"other-proof.json",different)
    run("build",spec,root/"other-platform","--baseline",root/"other-proof.json",
        expect_error="different capture configuration")
    if font:
        (src/("label"+font.suffix)).write_bytes(b"bad")
        run("build",spec,root/"broken-font",expect_error="Bundled font did not cover")
    print("Capture:",proof["chromium"],"cargo MAE:",proof["views"]["cargo/native"]["rgb_mae"])

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=browser)
        page = browser.new_page(viewport={"width":1000,"height":920}, device_scale_factor=1)
        requests, errors = [], []
        page.route("http*://**",lambda route:(requests.append(route.request.url),route.abort()))
        page.on("pageerror", lambda e:errors.append(str(e)))
        page.goto((kit/"index.html").as_uri())
        frame = page.frame_locator("#frame")
        fixed = frame.locator(".scene")
        expect(fixed).to_be_visible(timeout=5000)
        expect(page.locator("#layers option")).to_have_count(10)
        before = fixed.screenshot()
        page.get_by_label("badge variant", exact=True).select_option("mint")
        page.get_by_role("button", name="Swap in scene").click()
        expect(frame.locator('[data-asset="badge"][src="../assets/badge--mint.png"]')).to_have_count(2)
        assert frame.locator("img").evaluate_all("(images) => Promise.all(images.map(i => i.decode())).then(() => true)")
        swapped = fixed.screenshot()
        diff = ImageChops.difference(Image.open(io.BytesIO(before)).convert("RGB"),Image.open(io.BytesIO(swapped)).convert("RGB"))
        mask = Image.new("L",diff.size)
        draw = ImageDraw.Draw(mask)
        for rect in [(28+8+387,32+8+92,28+8+387+63,32+8+92+63),(28+8+20,32+8+13,28+8+20+21,32+8+13+21)]:
            draw.rectangle(rect,fill=255)
        assert diff.getbbox() and not ImageChops.multiply(diff,ImageChops.invert(mask).convert("RGB")).getbbox()
        page.get_by_label("Paint order").select_option("chrome/reward/label")
        page.get_by_label("Edit selected text").fill("Reserve updated")
        expect(frame.get_by_text("Reserve updated")).to_be_visible()
        expect(frame.locator('[data-layer="space"]')).to_be_hidden()
        page.get_by_label("Matte", exact=True).select_option("black")
        expect(page.locator("#preview")).to_have_css("background-color","rgb(0, 0, 0)")
        page.get_by_role("button",name="Reset changes").click()
        expect(frame.get_by_text("Flight reserve")).to_be_visible()
        expect(frame.locator('[src="../assets/badge--gold.png"]')).to_have_count(2)
        page.get_by_label("UI off").check()
        expect(frame.locator('[data-layer="chrome"]')).to_be_hidden()
        expect(fixed).to_have_css("background-color","rgb(255, 255, 255)")
        page.get_by_role("button",name="Replay layers").click()
        expect(frame.get_by_text("Flight reserve")).to_be_visible()
        page.get_by_label("Scene",exact=True).select_option("promo")
        page.get_by_label("Viewport").select_option("390")
        page.set_viewport_size({"width":390,"height":820})
        expect(frame.get_by_text("Keep your squad supplied.")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth") == 390
        page.goto((root/"review.html").as_uri())
        expect(frame.get_by_text("ORBITAL SUPPLY")).to_be_visible(timeout=5000)
        expect(frame.locator('[data-asset="frame"]')).to_have_css(
            "border-image-source", re.compile(r"data:image/png;base64,"))
        assert frame.locator("img").evaluate_all("(images) => Promise.all(images.map(i => i.decode())).then(() => true)")
        end = page.locator("#assets a[download]").first
        with page.expect_download(timeout=5000) as downloaded:
            end.click()
        assert downloaded.value.path().read_bytes().startswith(b"\x89PNG")
        assert not requests and not errors,(requests,errors)
        page.set_viewport_size({"width":1080,"height":920})
        page.evaluate("window.scrollTo(0,0)")
        page.screenshot(path=root/"demo.png")
        browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser",type=lambda s:str(Path(s).resolve()))
    parser.add_argument("--keep",type=Path)
    parser.add_argument("--font",type=Path,help="Optional WOFF or WOFF2 to exercise real glyph checks")
    parser.add_argument("--license",type=Path)
    args = parser.parse_args()
    if bool(args.font) != bool(args.license):
        parser.error("--font and --license must be supplied together")
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH",str(Path(sys.prefix)/".browsers"))
    if args.keep:
        args.keep.mkdir()
    with (nullcontext(str(args.keep.resolve())) if args.keep else tempfile.TemporaryDirectory()) as path:
        font, license_file = args.font, args.license
        if not font:
            fixtures = Path(__file__).with_name("fixtures")
            font = Path(path) / "fixture.woff"
            font.write_bytes(base64.b64decode((fixtures / "inter-fixture.woff.b64").read_bytes()))
            license_file = fixtures / "OFL.txt"
        loop(Path(path),args.browser,font,license_file)
    print("PASS: offline builds, gate, archive, layer replay, swaps, text edits, mobile and downloads")


if __name__ == "__main__":
    main()
