"""Build and review an offline web resource kit from a local scene specification."""
import argparse
import base64
import hashlib
from collections import Counter
import html
import json
import mimetypes
import os
import platform
from pathlib import Path
import re
import shutil
import sys
import tempfile
import zipfile

from PIL import Image, ImageChops, ImageDraw

HERE = Path(__file__).resolve().parent
ID = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*\Z")
COLOR = re.compile(r"#[\da-fA-F]{6}\Z")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def ident(value):
    require(isinstance(value, str) and ID.fullmatch(value), f"Invalid ID: {value!r}")
    return value


def local(root, value, suffixes):
    require(isinstance(value, str) and not Path(value).is_absolute(), "Use a project-relative file")
    path = (root / value).resolve()
    require(path.is_relative_to(root) and path.is_file() and path.suffix.lower() in suffixes,
            f"Missing or unsupported project file: {value}")
    return path


def integers(values, length, low=0, high=16384):
    require(isinstance(values, list) and len(values) == length and
            all(type(n) is int and low <= n <= high for n in values), f"Invalid coordinates: {values}")
    return values


def rgb(path):
    with Image.open(path) as im:
        return im.convert("RGB")


def carve(source, box, polygon=None):
    x, y, w, h = integers(box, 4)
    require(w > 0 and h > 0 and w*h <= 16_000_000, "Invalid crop dimensions")
    with Image.open(source) as im:
        require(x+w <= im.width and y+h <= im.height, "Crop exceeds source")
        im = im.convert("RGBA").crop((x, y, x+w, y+h))
    if polygon is not None:
        require(len(polygon) >= 3, "A matte needs at least three points")
        for point in polygon:
            px, py = integers(point, 2)
            require(px <= w and py <= h, "Matte points are relative to the crop")
        scale = 4 if w*h <= 4_000_000 else 2
        mask = Image.new("L", (w*scale, h*scale))
        ImageDraw.Draw(mask).polygon([(px*scale, py*scale) for px, py in polygon], fill=255)
        alpha = ImageChops.multiply(im.getchannel("A"), mask.resize(im.size, Image.Resampling.BOX))
        im.putalpha(alpha)
    return im


def measure(ref, out, diff_path=None):
    require(ref.size == out.size, f"Size mismatch: {ref.size} vs {out.size}")
    diff = ImageChops.difference(ref, out)
    channels = diff.split()
    high = ImageChops.lighter(ImageChops.lighter(*channels[:2]), channels[2])
    hist = high.histogram()
    pixels = ref.width * ref.height
    changed = pixels - hist[0]
    energy = sum(n*count for channel in channels for n, count in enumerate(channel.histogram()))
    if diff_path:
        high.point([min(255, n*4) for n in range(256)]).save(diff_path)
    return {"rgb_mae": round(energy / (pixels*3), 9), "changed_pixels": changed,
            "changed_percent": round(100*changed / pixels, 6), "gt24_pixels": sum(hist[25:]),
            "pixel_perfect": changed == 0}


def esc(value):
    return html.escape(str(value), quote=True)


def color(value):
    require(isinstance(value, str) and COLOR.fullmatch(value), f"Invalid color: {value}")
    return value


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")


class Kit:
    def __init__(self, spec, out):
        self.spec = spec
        self.src, self.out = spec.parent, out
        self.data = json.loads(spec.read_text(encoding="utf-8"))
        require(self.data.get("version") == 1, "Specify version: 1")
        self.assets = {}
        self.fonts = {}
        self.expanded_count = 0

    def files(self):
        for folder in ("assets", "fonts", "scenes", "proof"):
            (self.out / folder).mkdir()
        for key, entry in self.data.get("assets", {}).items():
            ident(key)
            variants = {}
            for variant, data in entry["variants"].items():
                ident(variant)
                src = local(self.src, data["file"], {".png", ".jpg", ".jpeg", ".webp"})
                if "crop" in data:
                    im = carve(src, data["crop"], data.get("polygon"))
                    with Image.open(src) as original:
                        require(im.size != original.size, "A full screenshot is not a carve-out")
                else:
                    require("polygon" not in data, "A polygon requires crop coordinates")
                    with Image.open(src) as original:
                        im = original.convert("RGBA")
                fname = f"assets/{key}--{variant}.png"
                im.save(self.out / fname)
                variants[variant] = {"file": fname, "size": list(im.size),
                                     "alpha": im.getchannel("A").getextrema()[0] < 255}
            require(variants, f"{key} has no variants")
            notes = entry.get("notes", "")
            self.assets[key] = {"role": entry.get("role", "art"), "notes": notes, "variants": variants}
        for key, entry in self.data.get("fonts", {}).items():
            ident(key)
            src = local(self.src, entry["file"], {".woff", ".woff2"})
            lic = local(self.src, entry["license"], {".txt", ".md"})
            dest = f"fonts/{key}{src.suffix.lower()}"
            destlic = f"fonts/{key}-license.txt"
            weight = integers([entry.get("weight", 400)], 1, 100, 900)[0]
            shutil.copyfile(src, self.out / dest)
            shutil.copyfile(lic, self.out / destlic)
            self.fonts[key] = {"file": dest, "license": destlic, "weight": weight}
            if "sha256" in entry:
                require(hashlib.sha256(src.read_bytes()).hexdigest()==entry["sha256"],
                        f"Bundled font identity changed: {key}")
                ps=entry.get("postscript")
                require(isinstance(ps,str) and 0<len(ps)<=160,"Missing physical font identity")
                axes=entry.get("axes") or {}
                require(isinstance(axes,dict) and len(axes)<=8 and
                        all(re.fullmatch(r"[A-Za-z0-9]{4}",k) and type(v) in {int,float}
                            and abs(v)<=10000 for k,v in axes.items()),"Invalid verified font axes")
                self.fonts[key].update(sha256=entry["sha256"],postscript=ps,axes=axes)
        shutil.copyfile(HERE / "scene.css", self.out / "scene.css")
        if self.data.get("css"):
            shutil.copyfile(local(self.src, self.data["css"], {".css"}), self.out / "theme.css")
        else:
            (self.out / "theme.css").write_text("", encoding="utf-8")

    def expand(self, nodes, bindings=None, chain=(), level=0):
        require(isinstance(nodes, list) and level <= 24, "Invalid or excessively nested layers")
        result = []
        seen = set()
        for raw in nodes:
            self.expanded_count += 1
            require(self.expanded_count <= 10000, "Too many expanded instances")
            require(isinstance(raw, dict), "Each node must be an object")
            node = {}
            for key, value in raw.items():
                if isinstance(value, str) and value.startswith("$"):
                    require(bindings is not None and value[1:] in bindings,
                            f"Unbound slot: {value}")
                    value = bindings[value[1:]]
                node[key] = value
            name = ident(node["id"])
            require(name not in seen, f"Duplicate sibling ID: {name}")
            seen.add(name)
            children = raw.get("children", [])
            if "component" in node:
                component = ident(node["component"])
                require(component not in chain, f"Cyclic component: {component}")
                definition = self.data["components"][component]
                slots = {**definition.get("slots", {})}
                for key, value in raw.get("slots", {}).items():
                    require(key in slots, f"Unknown {component} slot: {key}")
                    if isinstance(value, str) and value.startswith("$"):
                        require(bindings is not None and value[1:] in bindings, f"Unbound slot: {value}")
                        value = bindings[value[1:]]
                    slots[key] = value
                require(not children, f"Component instance cannot override children: {name}")
                children = self.expand(definition["nodes"], slots, (*chain, component), level+1)
                node["class"] = " ".join(filter(None, (definition.get("class"), node.get("class"))))
            else:
                children = self.expand(children, bindings, chain, level+1) if children else []
            node["children"] = children
            node.pop("slots", None)
            result.append(node)
        return result

    def build(self):
        self.files()
        scenes, references = [], {}
        ids = set()
        require(self.data["scenes"], "At least one scene is required")
        for scene in self.data["scenes"]:
            key = ident(scene["id"])
            require(key not in ids, f"Duplicate scene: {key}")
            ids.add(key)
            size = w, h = integers(scene["size"], 2, 1)
            require(w*h <= 24_000_000, "Scene too large")
            layout = scene.get("layout", "fixed")
            require(layout in {"fixed", "responsive"}, f"Invalid layout: {layout}")
            label = scene.get("title", key)
            background = color(scene.get("background", "#ffffff"))
            layers = self.expand(scene["nodes"])
            views = []
            if "reference" in scene:
                views.append({"id": "native", "file": scene["reference"], "size": size})
            for view in scene.get("views", []):
                require(view["id"] not in {"native", "reflow-390"}, f"Reserved view ID: {view['id']}")
                views.append(view)
            for view in views:
                name = ident(view["id"])
                require((key, name) not in references, f"Duplicate view: {key}/{name}")
                vw, vh = integers(view["size"], 2, 1)
                path = local(self.src, view["file"], {".png", ".jpg", ".jpeg", ".webp"})
                image = rgb(path)
                require(image.size == (vw, vh), f"Reference size mismatch: {key}/{name}")
                references[(key, name)] = (vw, vh, image)
            item = {"id": key, "title": label, "size": size, "layout": layout,
                    "background": background, "registration": scene.get("registration"), "layers": layers}
            if "separation" in scene:
                from ownership import declare
                require(layout == "fixed" and (key, "native") in references,
                        "Separation needs a fixed, native reference")
                raw = scene["separation"]
                require(isinstance(raw, dict), "Separation inventory must be an object")
                item["separation"] = {**raw}
                setting, _, owners = declare(item)
                mask = local(self.src, raw.get("inferred_mask"), {".png"})
                with Image.open(mask) as img:
                    alpha = img.convert("L")
                    hist = alpha.histogram()
                    require(alpha.size == (w,h) and hist[0] and 0 < hist[255] <= .72*w*h and not sum(hist[1:255]),
                            "Expected a binary native inferred mask with enough visible setting")
                    path = f"proof/{key}--inferred.png"
                    alpha.save(self.out / path)
                    item["separation"]["inferred_mask"] = path
                if "receipt" in raw:
                    receipt = local(self.src, raw["receipt"], {".json"})
                    saved = receipt.read_bytes()
                    output = json.loads(saved)
                    details = output.get("preparation") if isinstance(output,dict) else None
                    recorded_plan = details.get("plan") if isinstance(details,dict) else None
                    require(isinstance(recorded_plan,dict)
                            and isinstance(recorded_plan.get("reference"),str)
                            and bool(recorded_plan["reference"])
                            and not Path(recorded_plan["reference"]).is_absolute()
                            and isinstance(recorded_plan.get("regions"),list)
                            and bool(recorded_plan["regions"]),
                            f"Separation receipt is missing its preparation plan: {key}")
                    node = owners[setting]
                    variants = self.assets[node["asset"]]["variants"]
                    variant = variants[node.get("variant",next(iter(variants)))]
                    source = references[(key,"native")][2]
                    expected = {
                        "reference_rgb_sha256": hashlib.sha256(source.tobytes()).hexdigest(),
                        "inferred_l_sha256": hashlib.sha256(alpha.tobytes()).hexdigest(),
                        "setting_rgb_sha256": hashlib.sha256(rgb(self.out/variant["file"]).tobytes()).hexdigest(),
                    }
                    require(isinstance(details,dict) and details.get("command") == "separate"
                            and details.get("size") == variant["size"] == [w,h]
                            and not variant["alpha"]
                            and all(details.get(k) == v for k,v in expected.items()),
                            f"Separation receipt does not match the reference, mask and setting: {key}")
                    path = f"proof/{key}--separation-receipt.json"
                    (self.out/path).write_bytes(saved)
                    item["separation"]["receipt"] = path
            if views:
                item["delivery"] = "draft"
            scenes.append(item)
        counts = Counter(n["asset"] for scene in scenes for n in walk(scene["layers"]) if "asset" in n)
        for asset, count in counts.items():
            self.assets[asset]["instances"] = count
        manifest = {"version": 1, "title": self.data.get("title", "Scene resource kit"),
                    "assets": self.assets, "fonts": self.fonts, "scenes": scenes,
                    "components": self.data.get("components", {}), "notes": self.data.get("notes", [])}
        return manifest, references


def walk(nodes):
    for node in nodes:
        yield node
        yield from walk(node["children"])


class SceneHTML:
    """One renderer; callers supply either relative or inline resource URLs."""
    def __init__(self, manifest, url, font_url):
        self.assets = manifest["assets"]
        self.fonts = manifest["fonts"]
        self.url = url
        self.font_css = "\n".join(
            f"@font-face{{font-family:kit-{ident(key)};font-weight:{f['weight']};src:url('{font_url(f['file'])}')}}"
            for key, f in self.fonts.items()
        )

    def page(self, scene):
        w, h = scene["size"]
        layout = scene["layout"]
        frame = f"width:{w}px;height:{h}px" if layout == "fixed" else f"max-width:{w}px;min-height:{h}px"
        markup = self.render(scene["layers"])
        title = scene["title"] + (" (draft)" if scene.get("delivery") == "draft" else "")
        return f'''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file: data:; style-src 'self' file: data: 'unsafe-inline'; font-src data:">
<title>{esc(title)}</title><link rel="stylesheet" href="{esc(self.url("scene.css"))}"><style>{self.font_css}</style>
<link rel="stylesheet" href="{esc(self.url("theme.css"))}">
<main class="scene {layout}" data-scene="{ident(scene['id'])}" style="{frame};background:{color(scene["background"])}">{markup}</main></html>'''

    def render(self, nodes, prefix=""):
        parts = []
        for n in nodes:
            name = n["id"]
            node_id = f"{prefix}/{name}" if prefix else name
            kind = n.get("kind", "group")
            cls = " ".join(ident(part) for part in n.get("class", "").split())
            style, attrs = [], []
            if "box" in n:
                x, y, w, h = integers(n["box"], 4, -16384)
                require(w > 0 and h > 0, "Box width and height must be positive")
                style += [f"position:absolute;left:{x}px;top:{y}px;width:{w}px;height:{h}px"]
            if "fill" in n:
                style.append(f"background:{color(n['fill'])}")
            if n.get("clip"):
                style.append("overflow:hidden")
            if "asset" in n:
                asset_id = n["asset"]
                definition = self.assets[asset_id]
                variant = n.get("variant", next(iter(definition["variants"])))
                asset = definition["variants"][variant]
                url = self.url(asset["file"])
                attrs += [f'data-asset="{esc(asset_id)}"', f'data-variant="{esc(variant)}"']
            if kind == "slice":
                require("asset" in n, "Slice requires an asset")
                t, r, b, l = integers(n["insets"], 4)
                fill_slice = type(n.get("fill_center", False)) is bool and n.get("fill_center", False)
                for v in definition["variants"].values():
                    aw, ah = v["size"]
                    require(l+r < aw and t+b < ah, f"Slice insets exceed {asset_id} variant bounds")
                if "box" in n:
                    require(w >= l+r and h >= t+b, "Slice box is smaller than its fixed insets")
                style += [f"border-width:{t}px {r}px {b}px {l}px;border-style:solid;border-color:transparent",
                          f"min-width:{l+r}px;min-height:{t+b}px", f"border-image-source:url('{url}')", f"border-image-slice:{t} {r} {b} {l}" +
                          (" fill" if fill_slice else "")]
            content = self.render(n["children"], node_id)
            tag = "div"
            if kind == "art":
                require("asset" in n and not content, "Art requires an asset and no children")
                tag = "img"
                aw, ah = asset["size"]
                attrs += [f'src="{esc(url)}"', f'alt="{esc(n.get("alt", ""))}"',
                          f'width="{aw}"', f'height="{ah}"']
            elif kind in {"text", "button"}:
                tag = n.get("tag", "span") if kind == "text" else "button"
                require(tag in ({"span", "p", "h1", "h2", "h3"} if kind == "text" else {"button"}),
                        f"Unsupported tag: {tag}")
                require(not content and "asset" not in n, "Live text has no image or children")
                if kind == "button":
                    attrs += ['type="button"']
                if n.get("font"):
                    font = ident(n["font"])
                    style += [f"font-family:kit-{font},sans-serif;font-weight:{self.fonts[font]['weight']}"]
                    attrs += [f'data-font="kit-{font}"']
                    postscript=self.fonts[font].get("postscript")
                    if postscript:
                        attrs.append(f'data-font-postscript="{esc(postscript)}"')
                        axes=self.fonts[font].get("axes") or {}
                        if axes:
                            decl=", ".join(f'"{k}" {v}' for k,v in sorted(axes.items()))
                            style.append(f"font-optical-sizing:none;font-variation-settings:{decl}")
                typography=n.get("typography")
                tx=ty=0
                if typography is not None:
                    require(isinstance(typography,dict) and set(typography) <= {"size","leading","x","y","align","tracking","word_spacing","ink"},
                            "Invalid live typography properties")
                    style.append("font-synthesis:none")
                    if "ink" in typography:
                        style.append(f"color:{color(typography['ink'])}")
                    for key,prop in (("size","font-size"),("leading","line-height")):
                        if key in typography:
                            value=typography[key]
                            require(type(value) in {int,float} and 1 <= value <= 300,
                                    "Invalid live typography size or line height")
                            style.append(f"{prop}:{value}px")
                    for key,prop in (("tracking","letter-spacing"),("word_spacing","word-spacing")):
                        if key in typography:
                            value=typography[key]
                            require(type(value) in {int,float} and -48 <= value <= 48,
                                    "Invalid live typography spacing in CSS pixels")
                            style.append(f"{prop}:{value}px")
                    if "align" in typography:
                        align=typography["align"]
                        require(align in {"left","center","right"},"Invalid live typography alignment")
                        justify={"left":"flex-start","center":"center","right":"flex-end"}[align]
                        style.extend((f"text-align:{align}",f"justify-content:{justify}"))
                    tx,ty=typography.get("x",0),typography.get("y",0)
                    require(type(tx) in {int,float} and type(ty) in {int,float} and abs(tx)<=24 and abs(ty)<=24,
                            "Invalid live typography offset")
                content = esc(n["text"])
                reserve=n.get("visual_space")
                if reserve:
                    attrs.append('data-graphic-space="true"')
                    width = reserve.get("width")
                    side = reserve.get("side")
                    require(type(width) in {int,float} and 0 < width <= 96 and side in {"left","right"},
                            "Invalid visual spacer for live text")
                    spacer = '<span aria-hidden="true" style="display:inline-block;width:' + str(width) + 'px"></span>'
                    shift = reserve.get("shift",0)
                    require(type(shift) is int and abs(shift) <= 24, "Invalid visual label alignment")
                    tx+=shift
                    # Keep no-op typography byte-equivalent to the prior renderer.
                    offset = f' style="position:relative;left:{tx}px' + (f';top:{ty}px' if ty else '') + '"' if tx or ty else ""
                    label = f'<span data-live-label{offset}>{content}</span>'
                    content = '<span>' + (spacer+label if side == "left" else label+spacer) + '</span>'
                elif tx or ty:
                    content = f'<span data-live-label style="position:relative;left:{tx}px;top:{ty}px">{content}</span>'
            else:
                require(kind in {"group", "slice"} and (kind == "slice" or "asset" not in n),
                        f"Unsupported layer: {kind}")
            role = ident(n.get("role", "content"))
            attrs += [f'data-layer="{esc(node_id)}"', f'data-role="{role}"', f'data-kind="{kind}"',
                      f'class="node {kind} {esc(cls)}"', f'style="{esc(";".join(style))}"']
            parts += [f"<{tag} {' '.join(attrs)}>" + (f"{content}</{tag}>" if tag != "img" else "")]
        return "\n".join(parts)


def check_variants(page, assets):
    page.evaluate("() => {" + (HERE / "bind-asset.js").read_text(encoding="utf-8") + "}")
    return page.evaluate("""async assets => {
      const placements = [...document.querySelectorAll("[data-asset]")];
      const layout = () => [...document.querySelectorAll("[data-layer]")].map(n => {
        const {x,y,width,height} = n.getBoundingClientRect();
        return [x,y,width,height,n.textContent];
      });
      const starting = JSON.stringify(layout());
      const checked = {};
      for (const id of new Set(placements.map(n => n.dataset.asset))) {
        const nodes = placements.filter(n => n.dataset.asset === id);
        const variants = Object.values(assets[id].variants);
        if (variants.length < 2) continue;
        for (const v of variants) {
          const image = new Image();
          image.src = "../" + v.file;
          await image.decode();
          nodes.forEach(node => bindAsset(node, image.getAttribute("src")));
          await Promise.all(nodes.filter(n => n.tagName === "IMG").map(n => n.decode()));
          if (JSON.stringify(layout()) !== starting) throw Error("Variant changes layout or text: " + id);
        }
        for (const node of nodes) {
          const v = assets[id].variants[node.dataset.variant];
          bindAsset(node, "../" + v.file);
        }
        await Promise.all(nodes.filter(n => n.tagName === "IMG").map(n => n.decode()));
        checked[id] = {variants: variants.length, placements: nodes.length};
      }
      return checked;
    }""", assets)


def capture(out, manifest, refs, executable):
    from playwright.sync_api import sync_playwright
    proof = {"dpr": 1, "platform": platform.system(), "arch": platform.machine(), "views": {}, "checks": {}}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=executable)
        proof["chromium"] = browser.version
        context = browser.new_context(device_scale_factor=1, reduced_motion="reduce")
        context.route(re.compile(r"^(https?|wss?):"), lambda route: route.abort())
        page = context.new_page()
        page.set_default_timeout(10000)
        cdp = context.new_cdp_session(page)
        cdp.send("DOM.enable")
        cdp.send("CSS.enable")
        for scene in manifest["scenes"]:
            key = scene["id"]
            candidates = [(name, *d) for (s, name), d in refs.items() if s == key]
            if not any(name == "native" for name, *_ in candidates):
                candidates.insert(0, ("native", *scene["size"], None))
            if scene["layout"] == "responsive" and not any(w == 390 for _, w, *_ in candidates):
                        candidates.append(("reflow-390", 390, scene["size"][1], None))
            for name, w, h, reference in candidates:
                page.set_viewport_size({"width": w, "height": h})
                page.goto((out / f"scenes/{key}.html").as_uri())
                decoded = page.evaluate("""async () => {
                  await document.fonts.ready;
                  return (await Promise.all([...document.images].map(
                    async i => { try { await i.decode(); return true } catch { return false } }
                  ))).every(Boolean);
                }""")
                require(decoded, f"Failed to decode artwork in {key}/{name}")
                width = page.evaluate("document.documentElement.scrollWidth")
                require(scene["layout"] == "fixed" or width <= w, f"Horizontal overflow in {key}/{name}: {width}px")
                rows = page.locator("[data-font]").evaluate_all("""nodes => nodes.map(n => ({
                    id:n.dataset.layer, family:n.dataset.font, postscript:n.dataset.fontPostscript, text:n.textContent.trim()
                })).filter(n => n.text)""")
                root = cdp.send("DOM.getDocument")["root"]["nodeId"]
                faces = {}
                for row in rows:
                    node = cdp.send("DOM.querySelector", {"nodeId": root,
                        "selector": f'[data-layer="{row["id"]}"]'})["nodeId"]
                    faces[row["id"]] = cdp.send("CSS.getPlatformFontsForNode", {"nodeId": node})["fonts"]
                    loaded = page.evaluate("(family) => [...document.fonts].some(f => f.family === family && f.status === 'loaded')",
                                           row["family"])
                    require(loaded and faces[row["id"]] and
                            all(f["isCustomFont"] and (not row.get("postscript") or
                                f.get("postScriptName")==row["postscript"]) for f in faces[row["id"]]),
                            f"Bundled font did not cover {key}/{name}/{row['id']}")
                base = f"proof/{key}--{name}"
                swaps = check_variants(page, manifest["assets"])
                page.screenshot(path=out / f"{base}-render.png", animations="disabled")
                result = {"size": [w, h], "swaps": swaps, "render": f"{base}-render.png", "fonts": faces,
                          "content_height": page.locator("main").evaluate("n => n.scrollHeight"),
                          "has_reference": reference is not None}
                if reference is not None:
                    reference.save(out / f"{base}-reference.png")
                    result.update({"reference": f"{base}-reference.png", "difference": f"{base}-diff.png",
                                   "reference_id": hashlib.sha256(reference.tobytes()).hexdigest()})
                    result.update(measure(reference, rgb(out / result["render"]), out / result["difference"]))
                proof["views"][f"{key}/{name}"] = result
                if reference is not None and name == "native" and "separation" in scene:
                    from ownership import audit
                    evidence = audit(page, out, scene, reference, base)
                    if receipt := scene["separation"].get("receipt"):
                        evidence["preparation_receipt"] = receipt
                        evidence["files"].append(receipt)
                    proof.setdefault("ownership", {})[key] = evidence
            proof["checks"][key] = {"image_decode": True, "font_audit": True,
                                    "reflow_tested": scene["layout"] == "responsive"}
        browser.close()
    if any(v["has_reference"] for v in proof["views"].values()):
        ownership = proof.get("ownership", {})
        proof["delivery"] = {"status":"draft", "reason":"Independent setting and asset review required",
                             "missing_ownership":[s["id"] for s in manifest["scenes"] if s["id"] not in ownership],
                             "rejected_ownership":[key for key, row in ownership.items()
                                                    if row["status"] == "rejected"]}
    return proof


def gating(proof, baseline):
    require(all(baseline.get(k) == proof[k] for k in ("dpr", "chromium", "platform", "arch")),
            "Baseline uses a different capture configuration (browser, DPR, OS or architecture)")
    compared = 0
    for name, old in baseline["views"].items():
        if not old["has_reference"]:
            continue
        new = proof["views"].get(name, {})
        require(new.get("reference_id") == old["reference_id"] and new.get("size") == old["size"],
                f"Baseline reference changed or went missing: {name}")
        require(new["rgb_mae"] <= old["rgb_mae"] and new["changed_pixels"] <= old["changed_pixels"],
                f"Regression in {name}: MAE {old['rgb_mae']} → {new['rgb_mae']}; "
                f"changed pixels {old['changed_pixels']} → {new['changed_pixels']}")
        compared += 1
    require(compared, "Baseline has no reference-backed views to compare")


def ownership_comparison(baseline, proof):
    # A cleared machine finding is not clearance of a visible defect.
    def scopes(report):
        for scene, row in report.get("ownership", {}).items():
            yield (scene, None), row["findings"], row["setting"]["render"]
            for family in row["families"]:
                yield (scene, family["id"]), family["findings"], family["hidden"]

    old, new = ({key: (findings, file) for key, findings, file in scopes(row)}
                for row in (baseline, proof))
    comparison = []
    for scene, family in sorted(old.keys() | new.keys(), key=lambda key: (key[0], key[1] or "")):
        before, before_file = old.get((scene, family), (None, None))
        after, after_file = new.get((scene, family), (None, None))
        if before or after or after is None:
            comparison.append({"scene": scene, "family": family, "before": before, "after": after,
                               "before_evidence": before_file, "after_evidence": after_file})
    return comparison


def validate_assets(manifest, refs, out):
    # Reject exact reference copies even when compressed or renamed.
    by_size = {}
    for _, _, im in refs.values():
        by_size.setdefault(im.size, []).append(im)
    for asset in manifest["assets"].values():
        for variant in asset["variants"].values():
            dims = tuple(variant["size"])
            if dims in by_size:
                actual = rgb(out / variant["file"])
                require(not any(ImageChops.difference(actual, im).getbbox() is None for im in by_size[dims]),
                        f"Reference cannot be shipped as an assembly asset: {variant['file']}")


def resource_uri(path):
    kind = {".woff": "font/woff", ".woff2": "font/woff2"}.get(
        path.suffix, mimetypes.guess_type(path.name)[0] or "application/octet-stream")
    return "data:" + kind + ";base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def resource_paths(manifest, proof):
    paths = {"scene.css", "theme.css", "manifest.json", "proof.json"}
    paths.update(v["file"] for a in manifest["assets"].values() for v in a["variants"].values())
    paths.update(f[k] for f in manifest["fonts"].values() for k in ("file", "license"))
    paths.update(v[k] for v in proof["views"].values()
                 for k in ("render", "reference", "difference") if k in v)
    for row in proof.get("ownership", {}).values():
        paths.update(row["files"])
    if path := proof.get("source_spec"):
        paths.add(path)
    return paths


def kit_file(root, name):
    rel = Path(name)
    require(not rel.is_absolute() and ".." not in rel.parts, "Kit path must be relative")
    path = root / rel
    require(path.is_file() and path.resolve() == path, f"Missing kit file or symbolic link: {name}")
    return path


def demo(manifest, proof, out, standalone=False):
    html_source = (HERE / "demo.html").read_text(encoding="utf-8")
    payload = {"manifest": manifest, "proof": proof}
    if standalone:
        files = {path: resource_uri(kit_file(out, path)) for path in sorted(resource_paths(manifest, proof))}
        renderer = SceneHTML(manifest, files.__getitem__, files.__getitem__)
        payload["pages"] = {s["id"]: renderer.page(s) for s in manifest["scenes"]}
        payload["files"] = files
        html_source = html_source.replace('<link rel="stylesheet" href="demo.css">',
            '<style>' + (HERE / "demo.css").read_text(encoding="utf-8") + '</style>')
        for name in ("bind-asset.js", "demo.js"):
            html_source = html_source.replace(f'<script defer src="{name}"></script>', "")
            html_source = html_source.replace('</body>',
                '<script>' + (HERE / name).read_text(encoding="utf-8") + '</script></body>')
    else:
        payload["pages"] = {s["id"]: kit_file(out, f"scenes/{ident(s['id'])}.html").read_text(encoding="utf-8")
                            for s in manifest["scenes"]}
        for name in ("demo.css", "bind-asset.js", "demo.js"):
            shutil.copyfile(HERE / name, out / name)
    data = json.dumps(payload, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    return html_source.replace("@DATA@", data)


def archive(out, dest, manifest, proof):
    require(not dest.exists() and not dest.is_relative_to(out), "Choose a new ZIP path outside the kit")
    paths = resource_paths(manifest, proof) | {"index.html", "demo.css", "demo.js", "bind-asset.js"}
    paths.update(f"scenes/{ident(scene['id'])}.html" for scene in manifest["scenes"])
    files = [(name, kit_file(out, name)) for name in sorted(paths)]
    with tempfile.TemporaryDirectory(prefix=".archive-", dir=dest.parent) as temp:
        staged = Path(temp) / "kit.zip"
        with zipfile.ZipFile(staged, "x", compression=zipfile.ZIP_DEFLATED) as z:
            for name, path in files:
                info = zipfile.ZipInfo(name)
                info.external_attr = 0o644 << 16
                z.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
            if any(view["has_reference"] for view in proof["views"].values()):
                marker = zipfile.ZipInfo("REVIEW-STATUS.txt")
                marker.external_attr = 0o644 << 16
                z.writestr(marker, "DRAFT: independently review setting, foreground ownership and matte edges."
                           + chr(10) + "Matching reference pixels alone are not approval." + chr(10))
        staged.rename(dest)


def build_kit(spec, out, browser, baseline=None):
    out = out.resolve()
    require(not out.exists(), "Output directory must not already exist")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".kit-", dir=out.parent) as tmp:
        stage = Path(tmp) / "kit"
        stage.mkdir()
        builder = Kit(spec.resolve(), stage)
        manifest, refs = builder.build()
        validate_assets(manifest, refs, stage)
        renderer = SceneHTML(manifest, lambda path: "../" + path, lambda path: resource_uri(stage / path))
        for scene in manifest["scenes"]:
            (stage / f"scenes/{scene['id']}.html").write_text(renderer.page(scene), encoding="utf-8")
        proof = capture(stage, manifest, refs, browser)
        if baseline:
            raw = baseline.read_bytes()
            previous = json.loads(raw)
            gating(proof, previous)
            if "ownership" in previous or "ownership" in proof:
                proof["ownership_comparison"] = {"baseline_sha256": hashlib.sha256(raw).hexdigest(),
                                                 "findings": ownership_comparison(previous, proof)}
        if "delivery" in proof:
            manifest["delivery"] = proof["delivery"]
            proof["source_spec"] = "scene-spec.json"
            write_json(stage / proof["source_spec"], builder.data)
        write_json(stage / "manifest.json", manifest)
        write_json(stage / "proof.json", proof)
        (stage / "index.html").write_text(demo(manifest, proof, stage), encoding="utf-8")
        stage.rename(out)
    return manifest, proof


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", help="Existing Chromium executable instead of pinned browser")
    commands = parser.add_subparsers(dest="command", required=True)
    b = commands.add_parser("build", help="Build and check scenes, proof, manifest and demo")
    b.add_argument("spec", type=Path)
    b.add_argument("output", type=Path, help="New directory for the portable kit")
    b.add_argument("--baseline", type=Path, help="Previous proof.json; reject regressions")
    commands.add_parser("doctor", help="Check if the installed Chromium can run")
    fonts = commands.add_parser("fonts", help="Inspect trusted system and portable font candidates")
    fonts.add_argument("family")
    fonts.add_argument("--weight", type=int, default=400)
    fonts.add_argument("--width", type=int, choices=range(1,10), default=5)
    fonts.add_argument("--text", default="")
    fonts.add_argument("--install", action="store_true", help="Explicitly prepare missing licensed font files from pinned upstream sources")
    fonts.add_argument("--cache", type=Path, default=Path.home()/".cache"/"scene-kit"/"fonts")
    z = commands.add_parser("archive", help="Bundle a previously built kit")
    z.add_argument("kit", type=Path)
    z.add_argument("output", type=Path)
    z.add_argument("--draft", action="store_true", help="Acknowledge screenshot kits need independent visual review")
    p = commands.add_parser("preview", help="Export a single-file review demo from a built kit")
    p.add_argument("kit", type=Path)
    p.add_argument("output", type=Path)
    sep = commands.add_parser("separate", help="Generate setting underpaint and art from coarse screenshot envelopes")
    sep.add_argument("plan", type=Path)
    sep.add_argument("output", type=Path)
    f = commands.add_parser("fit", help="Fit an authored fixed layer's position and verify in Chromium")
    f.add_argument("spec", type=Path)
    f.add_argument("output", type=Path, help="New candidate spec beside the input")
    f.add_argument("--scene", help="Limit search to one scene")
    f.add_argument("--layer", help="Explicit layer path; omit to find a candidate automatically")
    f.add_argument("--radius", type=int, help="Search radius in CSS pixels (default: 8 automatic, 40 explicit; maximum 48)")
    t = commands.add_parser("trial", help="Build and evaluate one bounded, screenshot-backed candidate")
    t.add_argument("spec", type=Path)
    t.add_argument("session", type=Path)
    mode = t.add_mutually_exclusive_group()
    mode.add_argument("--auto-fit", action="store_true", help="Run bounded automatic geometry passes")
    mode.add_argument("--shared-fit", action="store_true", help="Fit declared shared component geometry")
    mode.add_argument("--graphic-fit", action="store_true", help="Recover isolated screenshot graphics near editable labels")
    t.add_argument("--type-fit", action="store_true", help="Fit declared live typography before optional graphic fitting")
    t.add_argument("--font-cache", type=Path, help="Enable offline preverified font_lookup candidates during --type-fit")
    args = parser.parse_args()
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path(sys.prefix) / ".browsers"))
    browser = str(Path(args.browser).resolve()) if args.browser else None
    if args.command == "fonts":
        from font_registry import inspect,prepare
        installed=prepare(args.family,args.weight,args.width,args.text,args.cache) if args.install else None
        found=inspect(args.family,args.weight,args.width,args.text,args.cache,browser)
        if installed is not None:
            found["prepared"]=installed
        print(json.dumps(found,indent=2))
        return
    if args.command == "separate":
        from separate import run
        print(json.dumps(run(args.plan.resolve(), args.output.resolve(), local=local, ident=ident), indent=2))
        return
    if args.command == "doctor":
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            with pw.chromium.launch(executable_path=browser) as chromium:
                print(f"Chromium {chromium.version} ready")
        return
    if args.command in {"archive", "preview"}:
        src = args.kit.resolve()
        require((src / "manifest.json").is_file() and (src / "index.html").is_file(), "Not a built kit")
        manifest = json.loads(kit_file(src, "manifest.json").read_text(encoding="utf-8"))
        proof = json.loads(kit_file(src, "proof.json").read_text(encoding="utf-8"))
        if args.command == "archive":
            require(args.draft or not any(v["has_reference"] for v in proof["views"].values()),
                    "Screenshot kit is a draft; review setting and independent artwork, then use archive --draft")
            archive(src, args.output.absolute(), manifest, proof)
        else:
            require(args.output.suffix.lower() == ".html", "Preview output must end in .html")
            content = demo(manifest, proof, src, standalone=True)
            with args.output.open("x", encoding="utf-8") as file:
                file.write(content)
        return
    if args.command == "fit":
        args.radius = args.radius if args.radius is not None else (40 if args.layer else 8)
        from geometry import run_fit
        print(json.dumps(run_fit(args, browser, build=build_kit, gate=gating), indent=2))
        return
    if args.command == "trial":
        from trial import run_auto_trial, run_trial
        spec, session = args.spec.resolve(), args.session.resolve()
        services = dict(build=build_kit, gate=gating, preview=demo)
        lookup=None
        if args.font_cache:
            require(args.type_fit,"--font-cache requires --type-fit")
            from font_registry import stage
            spec,lookup=stage(spec,args.font_cache)
        if args.type_fit:
            require(not (args.auto_fit or args.shared_fit), "Run alignment and typography in separate trials")
            from type_fit import run_type_trial

            def renderer(manifest, kit):
                return SceneHTML(manifest, lambda path: "../"+path, lambda path: resource_uri(kit/path))

            if args.graphic_fit:
                from graphic_fit import run_graphic_trial
                from trial import save_state
                require(not session.exists() or not any(session.iterdir()), "Choose an empty stacked trial session")
                typed = run_type_trial(spec, session/"typography", browser, renderer=renderer, **services)
                state = {"typography":typed, "accepted":None}
                if typed["accepted"]:
                    accepted_spec=spec.parent/typed["type_fit"]["accepted_spec"]
                    graphics=run_graphic_trial(accepted_spec,session/"graphics",browser,**services)
                    state["graphics"]=graphics
                    accepted,stage=(graphics["accepted"],"graphics") if graphics["accepted"] else (typed["accepted"],"typography")
                    state["accepted"]={k: stage+"/"+v for k,v in accepted.items()}
                save_state(session,state)
            else:
                state = run_type_trial(spec,session,browser,renderer=renderer,**services)
        elif args.auto_fit:
            from geometry import run_fit

            def fit(current, output):
                return run_fit(argparse.Namespace(spec=current, output=output, scene=None,
                                                  layer=None, radius=8),
                               browser, build=build_kit, gate=gating)

            state = run_auto_trial(spec, session, browser, fit=fit, **services)
        elif args.shared_fit:
            from shared_trial import run_shared_trial
            state = run_shared_trial(spec, session, browser, **services)
        elif args.graphic_fit:
            from graphic_fit import run_graphic_trial
            state = run_graphic_trial(spec, session, browser, **services)
        else:
            state = run_trial(spec, session, browser, **services)
        if lookup is not None:
            from trial import save_state
            state["font_lookup"]=lookup
            save_state(session,state)
        if state["accepted"]:
            accepted_proof = json.loads((session / state["accepted"]["kit"] / "proof.json").read_text(encoding="utf-8"))
            if "delivery" in accepted_proof:
                state["delivery"] = accepted_proof["delivery"]
                from trial import save_state
                save_state(session, state)
        print(json.dumps(state, ensure_ascii=False, indent=2))
        return
    build_kit(args.spec, args.output, browser, args.baseline)
    print(args.output.resolve() / "index.html")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError) as error:
        sys.exit(f"Scene kit: {error}")
