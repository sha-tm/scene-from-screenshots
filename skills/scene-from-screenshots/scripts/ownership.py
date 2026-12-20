"""Native ablation evidence for explicit setting and foreground ownership."""
from io import BytesIO
import re

from PIL import Image, ImageChops, ImageFilter


def require(ok, message):
    if not ok:
        raise ValueError(f"Ownership: {message}")


def ident(value):
    return isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", value)


def declare(scene):
    config = scene["separation"]
    fields = {"setting", "families", "inferred_mask"}
    require(isinstance(config, dict) and fields <= set(config) <= fields|{"receipt"},
            "expected setting, families, inferred_mask and optional receipt")
    layers = {node["id"]: node for node in scene["layers"]}
    width, height = scene["size"]
    setting, families = config["setting"], config["families"]
    require(ident(setting) and setting in layers, "setting must be a top-level layer")
    node = layers[setting]
    require(node.get("kind") == "art" and node.get("asset") and not node.get("children")
            and list(node.get("box", ())) == [0, 0, width, height], "setting must be one full-canvas art layer")
    require(isinstance(families, list) and 1 <= len(families) <= 24, "declare one to 24 families")
    ids, owners = set(), {setting}
    for family in families:
        require(isinstance(family, dict) and set(family) == {"id", "owner", "box"}, "each family needs id, owner and box")
        name, owner, box = family["id"], family["owner"], family["box"]
        require(ident(name) and name not in ids, "family IDs must be unique")
        require(ident(owner) and owner in layers and owner not in owners, "families need distinct top-level owners")
        require(isinstance(box, list) and len(box) == 4 and all(type(n) is int for n in box), "expected native [x,y,w,h]")
        x, y, w, h = box
        require(x >= 0 and y >= 0 and w > 0 and h > 0 and x+w <= width and y+h <= height,
                "family box lies outside the native scene")
        ids.add(name)
        owners.add(owner)
    require(owners == set(layers), "every top-level layer needs a declared owner")
    return setting, families, layers


def pixel_magnitude(a, b):
    r, g, blue = ImageChops.difference(a, b).split()
    return ImageChops.lighter(ImageChops.lighter(r, g), blue)


def pixels(a, b, tolerance=0):
    return sum(pixel_magnitude(a,b).histogram()[tolerance+1:])


def audit(page, out, scene, reference, base):
    """Produce evidence without treating RGB equivalence as proof of clean scenery."""
    setting, families, layers = declare(scene)
    require(scene.get("layout") == "fixed" and reference is not None, "a fixed scene and native reference are required")
    with Image.open(out / f"{base}-render.png") as im:
        baseline = im.convert("RGB")
    reference = reference.convert("RGB")
    width, height = baseline.size
    all_ids = list(layers)
    state = page.evaluate("""ids => {
      const root=document.querySelector('main.scene');
      const nodes=ids.map(id=>[...root.children].find(n=>n.dataset.layer===id));
      if(nodes.some(n=>!n)) throw Error('missing top-level owner');
      return [root.getAttribute('style'),nodes.map(n=>n.getAttribute('style'))];
    }""", all_ids)
    require(page.locator(f'[data-layer="{setting}"]').evaluate(
        "n => n.tagName==='IMG' && new URL(n.currentSrc).pathname.toLowerCase().endsWith('.png')"),
        "setting must resolve to a PNG")
    files = []

    def style(hidden=(), move=None, matte=None):
        page.evaluate("""([ids,original,hidden,move,matte]) => {
          const root=document.querySelector('main.scene');
          const restore=(n,s)=>s===null ? n.removeAttribute('style') : n.setAttribute('style',s);
          const nodes=new Map([...root.children].map(n=>[n.dataset.layer,n]));
          restore(root,original[0]);
          for(const [i,id] of ids.entries()){
            const n=nodes.get(id);
            restore(n,original[1][i]);
            if(hidden.includes(id)) n.style.setProperty('opacity','0','important');
            if(move && move[0]===id){
              const transform=getComputedStyle(n).transform;
              n.style.setProperty('transform','translate('+move[1]+'px,'+move[2]+'px)'
                +(transform==='none'?'':' '+transform),'important');
            }
          }
          if(matte) root.style.setProperty('background',matte,'important');
        }""", [all_ids, state, list(hidden), move, matte])

    def capture(suffix, crop=None, **options):
        style(**options)
        path = f"{base}-ownership-{suffix}.png"
        encoded = page.screenshot(animations="disabled")
        with Image.open(BytesIO(encoded)) as im:
            image = im.convert("RGB")
        (image.crop(crop) if crop else image).save(out / path)
        files.append(path)
        return image, path

    records = []
    findings = []
    try:
        only_setting, setting_path = capture("setting", hidden=[key for key in all_ids if key != setting])
        with Image.open(out / scene["separation"]["inferred_mask"]) as img:
            inferred = img.convert("L")
        off_mask = ImageChops.multiply(pixel_magnitude(reference,only_setting),ImageChops.invert(inferred))
        outside = sum(off_mask.histogram()[1:])
        if outside:
            findings.append("Setting changes original scenery outside the declared inferred areas")
        for i, family in enumerate(families):
            owner = family["owner"]
            x, y, w, h = family["box"]
            patch = (x, y, x+w, y+h)
            hidden, path = capture(f"family-{i}-hidden", crop=patch, hidden=[owner])
            target = reference.crop(patch)
            changed = pixels(baseline.crop(patch), hidden.crop(patch))
            # Minor encoding drift cannot turn a baked figure into ownership.
            remains = pixels(target, hidden.crop(patch), tolerance=6)
            setting_delta = pixels(target, only_setting.crop(patch), tolerance=6)
            signal = pixels(baseline.crop(patch), hidden.crop(patch), tolerance=6)
            record = {**family, "hidden": path, "removal_changed_pixels": changed,
                      "hidden_reference_changed_pixels": remains,
                      "setting_reference_changed_pixels": setting_delta,
                      "removal_significant_pixels": signal, "findings": []}
            inside = Image.new("L",baseline.size,255)
            inside.paste(0,patch)
            outside_owner = sum(ImageChops.multiply(pixel_magnitude(baseline,hidden),inside).histogram()[7:])
            record["outside_owner_significant_pixels"] = outside_owner
            if outside_owner:
                record["findings"].append("Hiding this owner changes paint outside its declared footprint")
            if not signal:
                record["findings"].append("Removing the owner does not meaningfully change its declared area")
            if not remains:
                record["findings"].append("Original paint remains after removing its owner")
            if not setting_delta:
                record["findings"].append("Setting-only area still matches the reference within six channel levels")
            choices = [(-min(24,x),0),(min(24,width-x-w),0),(0,-min(24,y)),(0,min(24,height-y-h))]
            dx, dy = max(choices, key=lambda offset: abs(offset[0])+abs(offset[1]))
            if dx or dy:
                moved, record["moved"] = capture(f"family-{i}-moved", crop=(min(x,x+dx),min(y,y+dy),max(x+w,x+w+dx),max(y+h,y+h+dy)),
                                                 move=[owner, dx, dy])
                record["move_px"] = [dx, dy]
                record["moved_changed_pixels"] = pixels(baseline, moved)
                if not record["moved_changed_pixels"]:
                    record["findings"].append("Moving the owner leaves the assembly unchanged")
            else:
                record["move_unavailable"] = "Declared area fills the native canvas"
            layer = layers[owner]
            solo = [key for key in all_ids if key != owner]
            if layer.get("kind") == "art" and not layer.get("children"):
                rim = 4
                area=(max(0,x-rim),max(0,y-rim),min(width,x+w+rim),min(height,y+h+rim))
                black,record["black"]=capture(f"family-{i}-black",crop=area,hidden=solo,matte="black")
                white,record["white"]=capture(f"family-{i}-white",crop=area,hidden=solo,matte="white")
                alpha = ImageChops.invert(pixel_magnitude(black.crop(area),white.crop(area)))
                edge = ImageChops.subtract(alpha.filter(ImageFilter.MaxFilter(3)),alpha.filter(ImageFilter.MinFilter(3)))
                rgb = reference.crop(area)
                outline = Image.new("RGB",rgb.size,"#19e4f0")
                path = f"{base}-ownership-family-{i}-source-overlay.png"
                Image.composite(outline,rgb,edge).save(out/path)
                files.append(path)
                record["source_overlay"] = path
                outer = Image.new("L",alpha.size,255)
                outer.paste(0,(x-area[0],y-area[1],x+w-area[0],y+h-area[1]))
                alpha_rim = ImageChops.multiply(alpha,outer).point(lambda a: 255 if a>6 else 0)
                if area != (x-rim,y-rim,x+w+rim,y+h+rim):
                    record["edge_context"] = "uncertain: insufficient outside rim"
                elif alpha_rim.getbbox():
                    record["edge_context"] = "uncertain: visible alpha reaches outside the declared art box"
                else:
                    record["edge_context"] = "review-required"
            elif layer.get("children"):
                _,record["panel_only"]=capture(f"family-{i}-panel-only",crop=patch,hidden=solo,matte="white")
            records.append(record)
    finally:
        style()
    setting_evidence = {"owner": setting, "render": setting_path, "outside_inferred_changed_pixels": outside}
    if inferred := scene["separation"].get("inferred_mask"):
        setting_evidence["inferred"] = inferred
        files.append(inferred)
    return {"status": "rejected" if findings or any(r["findings"] for r in records) else "review-required",
            "visual_review_required": True, "findings": findings, "files": files,
            "setting": setting_evidence, "families": records}
