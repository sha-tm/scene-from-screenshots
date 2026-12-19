"""Find and verify small, integer translations of authored scene layers."""
from contextlib import contextmanager
import hashlib
import io
import json
import os
import re
import tempfile
from pathlib import Path

from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright


MAX_RADIUS = 48
FINALISTS = 12
MAX_AUTO_SCENES = 4
MAX_AUTO_LAYERS = 12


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


def collateral(before, after, hidden_before, hidden_after):
    """Only allow differences on pixels the selected layer actually paints."""
    if pixel_delta(hidden_before, hidden_after).getbbox() is not None:
        return True
    painted = ImageChops.lighter(magnitude(pixel_delta(before, hidden_before)),
                                 magnitude(pixel_delta(after, hidden_after)))
    changed = magnitude(pixel_delta(before, after))
    return bool(ImageChops.multiply(changed, painted.point(lambda n: 0 if n else 255)).getbbox())


def explicit_box(node):
    box = node.get("box")
    return isinstance(box, list) and len(box) == 4 and all(type(n) is int for n in box)


def paths(nodes, parents=(), backdrop=False):
    for node in nodes:
        path = (*parents, node["id"])
        # These paint the environment, not independently repositionable UI.
        fixed = backdrop or node.get("role") in {"backdrop", "background", "scenery"}
        if explicit_box(node) and not fixed and node["box"][2] > 0 and node["box"][3] > 0:
            yield "/".join(path)
        yield from paths(node.get("children", []), path, fixed)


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
    if not explicit_box(target):
        raise ValueError("Selected layer must have an explicit integer box")
    return target


@contextmanager
def scene_capture(chromium, kit, scene_id, ref):
    context = chromium.new_context(viewport={"width": ref.width, "height": ref.height},
                                   device_scale_factor=1, reduced_motion="reduce")
    try:
        context.route(re.compile(r"^(https?|wss?):"), lambda route: route.abort())
        page = context.new_page()
        page.goto((kit / f"scenes/{scene_id}.html").as_uri())
        page.evaluate("async () => {await document.fonts.ready; await Promise.all([...document.images].map(img => img.decode()))}")

        def snap():
            return Image.open(io.BytesIO(page.screenshot(animations="disabled"))).convert("RGB")
        yield page, snap
    finally:
        context.close()


def rank_paths(page, eligible, baseline, ref):
    # Rank by the error inside the rendered rectangles before spending browser captures.
    residual = pixel_delta(baseline, ref)
    rectangles = page.evaluate("""() => [...document.querySelectorAll('[data-layer]')].map(n => {
        const {left, top, right, bottom} = n.getBoundingClientRect();
        return [n.dataset.layer, Math.floor(left), Math.floor(top), Math.ceil(right), Math.ceil(bottom)];
    })""")
    scores = []
    for path, left, top, right, bottom in rectangles:
        if path not in eligible:
            continue
        box = max(0, left), max(0, top), min(ref.width, right), min(ref.height, bottom)
        if box[2] > box[0] and box[3] > box[1]:
            scores.append((-error(residual.crop(box)), path))
    return [path for score, path in sorted(scores)[:MAX_AUTO_LAYERS] if score < 0]


def fit_layer(page, snap, path, baseline, ref, radius, before_error, before_changed):
    layer = page.locator(f'[data-layer="{path}"]')
    positions = """selected => Array.from(document.querySelectorAll('[data-layer]'))
        .filter(n => n.dataset.layer !== selected && !n.dataset.layer.startsWith(selected+'/'))
        .map(n => [n.dataset.layer, ...['x','y','width','height'].map(k => n.getBoundingClientRect()[k])])"""
    fixed_neighbors = page.evaluate(positions, path)
    origin = layer.evaluate("""n => [n.style.left, n.style.top, n.style.opacity]""")
    if not (origin[0].endswith("px") and origin[1].endswith("px")):
        return None, 0

    def hide():
        layer.evaluate("n => n.style.opacity = '0'")
        return snap()

    def move(dx, dy):
        layer.evaluate("""(n, [left, top, opacity, dx, dy]) => {
            n.style.left = dx ? (parseFloat(left) + dx) + 'px' : left;
            n.style.top = dy ? (parseFloat(top) + dy) + 'px' : top;
            n.style.opacity = opacity;
        }""", [*origin, dx, dy])

    try:
        hidden = hide()
        move(0, 0)
        try:
            _, candidates = propose(baseline, hidden, ref, radius)
        except ValueError:
            return None, 0
        best = None
        for dx, dy in candidates:
            move(dx, dy)
            if page.evaluate(positions, path) != fixed_neighbors:
                continue
            image = snap()
            delta = pixel_delta(image, ref)
            changed = ref.width*ref.height - magnitude(delta).histogram()[0]
            key = error(delta), changed, abs(dx)+abs(dy), dx, dy
            if (key[0] < before_error and changed <= before_changed and
                    (best is None or key < best[0]) and
                    not collateral(baseline, image, hidden, hide())):
                best = (key, hashlib.sha256(image.tobytes()).digest())
        return best, len(candidates)
    finally:
        move(0, 0)


def search(base, data, proof, browser, args):
    automatic = args.layer is None
    scenes = [s for s in data["scenes"] if s.get("reference") and
              s.get("layout", "fixed") == "fixed" and (not args.scene or s["id"] == args.scene)]
    if not scenes:
        raise ValueError("Select a fixed scene with a native reference")
    if automatic and len(scenes) > MAX_AUTO_SCENES:
        raise ValueError(f"Automatic fitting supports up to {MAX_AUTO_SCENES} scenes at once; choose --scene")
    choices, total_paths, total_offsets = [], 0, 0
    with sync_playwright() as pw, pw.chromium.launch(executable_path=browser) as chromium:
        for scene in scenes:
            scene_id = scene["id"]
            view = proof["views"][f"{scene_id}/native"]
            ref = read_rgb(base / view["reference"])
            baseline = read_rgb(base / view["render"])
            residual = pixel_delta(baseline, ref)
            before_error = error(residual)
            before_changed = ref.width*ref.height - magnitude(residual).histogram()[0]
            if before_error == 0:
                continue
            with scene_capture(chromium, base, scene_id, ref) as (page, snap):
                if pixel_delta(snap(), baseline).getbbox() is not None:
                    raise ValueError("Browser capture differs from the baseline; make the scene stable before fitting")
                selected = (rank_paths(page, set(paths(scene["nodes"])), baseline, ref)
                            if automatic else [args.layer])
                total_paths += len(selected)
                for path in selected:
                    best, tested = fit_layer(page, snap, path, baseline, ref, args.radius,
                                             before_error, before_changed)
                    total_offsets += tested
                    if best:
                        key, capture_digest = best
                        rank = (key[0]-before_error, key[1]-before_changed, *key[2:], scene_id, path)
                        choices.append((rank, capture_digest))
    # Keep one candidate per layer; ranked by absolute pixels repaired across native views.
    return sorted(choices, key=lambda x: x[0]), total_paths, total_offsets


def run_fit(args, browser, *, build, gate):
    spec_path = args.spec.resolve()
    data = json.loads(spec_path.read_text(encoding="utf-8"))
    if not 1 <= args.radius <= MAX_RADIUS:
        raise ValueError(f"--radius must be between 1 and {MAX_RADIUS}")
    if args.layer and not args.scene:
        raise ValueError("--layer requires --scene")
    ids = ([args.scene] if args.scene else []) + (args.layer.split("/") if args.layer else [])
    if not all(re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", part) for part in ids):
        raise ValueError("Use lowercase kebab-case scene and layer IDs")
    if args.layer:
        spec_layer(data, args.scene, args.layer)
    dest = args.output.resolve()
    if dest.exists() or dest.parent != spec_path.parent:
        raise ValueError("Choose a new output spec beside the input spec to preserve relative assets")
    with tempfile.TemporaryDirectory(prefix="scene-fit-") as work:
        base = Path(work) / "baseline"
        _, proof = build(spec_path, base, browser)
        choices, layers, candidates = search(base, data, proof, browser, args)
        result = {"decision": "unchanged", "verified_candidates": candidates, "searched_layers": layers}
        reason = "No safe improvement within the search radius"
        for index, (rank, capture_digest) in enumerate(choices[:FINALISTS]):
            _, _, _, dx, dy, scene_id, path = rank
            target = spec_layer(data, scene_id, path)
            old_box = target["box"].copy()
            target["box"][:2] = [old_box[0]+dx, old_box[1]+dy]
            # Keep the temporary spec beside the caller's spec; asset paths stay relative.
            fd, tempname = tempfile.mkstemp(dir=spec_path.parent, prefix=".fit-", suffix=".json")
            tmp = Path(tempname)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as file:
                    json.dump(data, file, ensure_ascii=False, indent=2)
                    file.write("\n")
                candidate = Path(work) / f"candidate-{index}"
                try:
                    _, updated = build(tmp, candidate, browser)
                    view_id = f"{scene_id}/native"
                    first, final = proof["views"][view_id], updated["views"][view_id]
                    gate(updated, proof)
                    for key, old in proof["views"].items():
                        if key.split("/", 1)[0] != scene_id and pixel_delta(
                            read_rgb(base / old["render"]),
                            read_rgb(candidate / updated["views"][key]["render"])
                        ).getbbox() is not None:
                            raise ValueError(f"Unedited scene changed in {key}")
                    rebuilt = hashlib.sha256(read_rgb(candidate / final["render"]).tobytes()).digest()
                    if final["rgb_mae"] >= first["rgb_mae"] or rebuilt != capture_digest:
                        raise ValueError("Rebuilt candidate failed the improvement or exact capture check")
                except ValueError as exc:
                    reason = str(exc)
                    continue
                with dest.open("x", encoding="utf-8") as file:
                    file.write(tmp.read_text(encoding="utf-8"))
                return {**result, "decision": "improved", "scene": scene_id, "layer": path,
                        "box_before": old_box, "box_after": target["box"].copy(),
                        "offset": [dx, dy], "output": str(dest), "unrelated_changed_pixels": 0,
                        "reference_views": {k: {"before": proof["views"][k]["rgb_mae"], "after": v["rgb_mae"]}
                                            for k, v in updated["views"].items() if v["has_reference"]}}
            finally:
                target["box"] = old_box
                tmp.unlink(missing_ok=True)
        return {**result, "reason": reason}
