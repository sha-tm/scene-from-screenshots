"""Find and verify small, integer translations of authored scene layers."""
import io
import json
import os
import re
import tempfile
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw
from playwright.sync_api import sync_playwright


MAX_RADIUS = 48
FINALISTS = 12


def read_rgb(path):
    with Image.open(path) as image:
        return image.convert("RGB")


def pixel_delta(a, b):
    return ImageChops.difference(a, b)


def magnitude(image):
    red, green, blue = image.split()
    return ImageChops.lighter(ImageChops.lighter(red, green), blue)


def error(delta):
    return sum((n % 256)*value for n, value in enumerate(delta.histogram()))


def shifted(box, dx, dy):
    l, t, r, b = box
    return l+dx, t+dy, r+dx, b+dy


def propose(current, hidden, reference, radius):
    influence = magnitude(pixel_delta(current, hidden))
    box = influence.getbbox()
    if not box:
        raise ValueError("Selected layer has no visible pixels")
    mask = influence.crop(box).point(lambda n: 255 if n >= 7 else 0)
    if mask.getbbox() is None:
        raise ValueError("Selected layer has too little visible contrast")
    template = current.crop(box)
    width, height = reference.size

    # Sparse samples are stable across platforms, independent of browser timing.
    step = max(1, max(template.size)//160)
    size = ((template.width+step-1)//step, (template.height+step-1)//step)
    if size != template.size:
        mask = mask.resize(size, Image.Resampling.BOX)
        template = template.resize(size, Image.Resampling.BOX)
    blank = Image.new("RGB", size)

    def similarity(dx, dy):
        area = shifted(box, dx, dy)
        if not (area[0] >= 0 and area[1] >= 0 and area[2] <= width and area[3] <= height):
            return None
        patch = reference.crop(area)
        if patch.size != size:
            patch = patch.resize(size, Image.Resampling.BOX)
        return error(Image.composite(pixel_delta(patch, template), blank, mask))

    coarse = list(range(-radius, radius+1, 2))
    coarse = sorted(set(coarse + [0, radius]))
    guesses = {}

    def add(dx, dy):
        if (dx, dy) not in guesses and (dx or dy) and abs(dx) <= radius and abs(dy) <= radius:
            score = similarity(dx, dy)
            if score is not None:
                guesses[(dx, dy)] = (score, abs(dx)+abs(dy), dx, dy)

    for y in coarse:
        for x in coarse:
            add(x, y)
    for _, _, x, y in sorted(guesses.values())[:FINALISTS]:
        for oy in (-1, 0, 1):
            for ox in (-1, 0, 1):
                add(x+ox, y+oy)
    return box, [(x, y) for _, _, x, y in sorted(guesses.values())[:FINALISTS]]


def outside_footprint(before, after, box, dx, dy):
    allowed = Image.new("L", before.size)
    draw = ImageDraw.Draw(allowed)
    for l, t, r, b in (box, shifted(box, dx, dy)):
        draw.rectangle((l, t, r-1, b-1), fill=255)
    changed = magnitude(pixel_delta(before, after))
    return bool(ImageChops.multiply(changed, ImageChops.invert(allowed)).getbbox())


def spec_layer(spec, scene_id, path):
    scene = next((scene for scene in spec["scenes"] if scene["id"] == scene_id), None)
    if scene is None or scene.get("layout", "fixed") != "fixed" or not scene.get("reference"):
        raise ValueError("Select a fixed scene with a native reference")
    nodes = scene["nodes"]
    for part in path.split("/"):
        matches = [node for node in nodes if node["id"] == part]
        if len(matches) != 1:
            raise ValueError("Select a directly authored layer or component instance, not a component definition")
        target = matches[0]
        nodes = target.get("children", [])
    box = target.get("box")
    if not isinstance(box, list) or len(box) != 4 or any(type(n) is not int for n in box):
        raise ValueError("Selected layer must have an explicit integer box")
    return target


def fit_in_browser(kit, scene_id, path, proof, browser, radius):
    view = proof["views"][f"{scene_id}/native"]
    ref = read_rgb(kit / view["reference"])
    baseline = read_rgb(kit / view["render"])
    baseline_residual = pixel_delta(baseline, ref)
    before_error = error(baseline_residual)
    before_changed = ref.width*ref.height - magnitude(baseline_residual).histogram()[0]
    if before_error == 0:
        return None, 0, None
    with sync_playwright() as pw, pw.chromium.launch(executable_path=browser) as chromium:
        context = chromium.new_context(viewport={"width": ref.width, "height": ref.height},
                                       device_scale_factor=1, reduced_motion="reduce")
        context.route(re.compile(r"^(https?|wss?):"), lambda route: route.abort())
        page = context.new_page()
        page.goto((kit / f"scenes/{scene_id}.html").as_uri())
        page.evaluate("async () => {await document.fonts.ready; await Promise.all([...document.images].map(img => img.decode()))}")
        layer = page.locator(f'[data-layer="{path}"]')
        positions = """selected => Array.from(document.querySelectorAll('[data-layer]'))
            .filter(n => n.dataset.layer !== selected && !n.dataset.layer.startsWith(selected+'/'))
            .map(n => [n.dataset.layer, ...['x','y','width','height'].map(k => n.getBoundingClientRect()[k])])"""
        fixed_neighbors = page.evaluate(positions, path)
        origin = layer.evaluate("""n => [n.style.left, n.style.top, n.style.opacity]""")
        if not (origin[0].endswith("px") and origin[1].endswith("px")):
            raise ValueError("Layer's browser position is not expressed in CSS pixels")
        def snap():
            return Image.open(io.BytesIO(page.screenshot(animations="disabled"))).convert("RGB")
        if pixel_delta(snap(), baseline).getbbox() is not None:
            raise ValueError("Browser capture differs from the baseline; make the scene stable before fitting")
        layer.evaluate("n => n.style.opacity = '0'")
        hidden = snap()
        layer.evaluate("(n, opacity) => n.style.opacity = opacity", origin[2])
        box, candidates = propose(baseline, hidden, ref, radius)
        best = None
        for dx, dy in candidates:
            layer.evaluate("""(n, [left, top, dx, dy]) => {
                n.style.left = (parseFloat(left) + dx) + 'px';
                n.style.top = (parseFloat(top) + dy) + 'px';
            }""", [*origin[:2], dx, dy])
            if page.evaluate(positions, path) != fixed_neighbors:
                continue
            image = snap()
            if outside_footprint(baseline, image, box, dx, dy):
                continue
            delta = pixel_delta(image, ref)
            changed = ref.width*ref.height - magnitude(delta).histogram()[0]
            key = error(delta), changed, abs(dx)+abs(dy), dx, dy
            if key[0] < before_error and changed <= before_changed and (best is None or key < best):
                best = key
    return best[-2:] if best else None, len(candidates), box


def run_fit(args, browser, *, build, gate):
    spec_path = args.spec.resolve()
    data = json.loads(spec_path.read_text(encoding="utf-8"))
    if not 1 <= args.radius <= MAX_RADIUS:
        raise ValueError(f"--radius must be between 1 and {MAX_RADIUS}")
    if not all(re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", part)
               for part in [args.scene, *args.layer.split("/")]):
        raise ValueError("Use lowercase kebab-case scene and layer IDs")
    target = spec_layer(data, args.scene, args.layer)
    dest = args.output.resolve()
    if dest.exists() or dest.parent != spec_path.parent:
        raise ValueError("Choose a new output spec beside the input spec to preserve relative assets")
    with tempfile.TemporaryDirectory(prefix="scene-fit-") as work:
        base = Path(work) / "baseline"
        _, proof = build(spec_path, base, browser)
        try:
            offset, verified, footprint = fit_in_browser(base, args.scene, args.layer, proof, browser, args.radius)
        except ValueError as exc:
            return {"decision": "unchanged", "reason": str(exc)}
        result = {"decision": "unchanged", "verified_candidates": verified, "scene": args.scene, "layer": args.layer}
        if offset is None:
            return {**result, "reason": "No safe improvement within the search radius"}
        old_box = target["box"].copy()
        target["box"][:2] = [old_box[0]+offset[0], old_box[1]+offset[1]]
        # Keep the temporary spec beside the caller's spec; all asset paths remain relative.
        fd, tempname = tempfile.mkstemp(dir=spec_path.parent, prefix=".fit-", suffix=".json")
        tmp = Path(tempname)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(data, file, ensure_ascii=False, indent=2)
                file.write("\n")
            candidate = Path(work) / "candidate"
            _, updated = build(tmp, candidate, browser)
            view_id = f"{args.scene}/native"
            first, final = proof["views"][view_id], updated["views"][view_id]
            try:
                gate(updated, proof)
                if final["rgb_mae"] >= first["rgb_mae"] or outside_footprint(
                    read_rgb(base / first["render"]), read_rgb(candidate / final["render"]),
                    footprint, *offset
                ):
                    raise ValueError("Rebuilt candidate failed the improvement or footprint check")
            except ValueError as exc:
                return {**result, "reason": str(exc)}
            with dest.open("x", encoding="utf-8") as file:
                file.write(tmp.read_text(encoding="utf-8"))
        finally:
            tmp.unlink(missing_ok=True)
        return {**result, "decision": "improved", "box_before": old_box, "box_after": target["box"],
                "offset": list(offset), "output": str(dest), "unrelated_changed_pixels": 0,
                "reference_views": {k: {"before": proof["views"][k]["rgb_mae"], "after": v["rgb_mae"]}
                                    for k, v in updated["views"].items() if v["has_reference"]}}
