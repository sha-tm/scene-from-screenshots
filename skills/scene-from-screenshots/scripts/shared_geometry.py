"""Fit explicitly related fixed components without flattening their resources."""
from contextlib import ExitStack
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
import re
from dataclasses import dataclass

from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

from geometry import collateral, error, explicit_box, magnitude, pixel_delta, read_rgb, scene_capture, spec_layer

FIELDS = ("width", "height", "gap_x", "gap_y", "inset_x", "inset_y")
IDENT = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
RADIUS = 4
MAX_GROUPS = 3
MAX_INSTANCES = 24
MAX_SCENES = 4
CHROMIUM_FINALISTS = 28
MAX_PROXY = 360
BEAM = 5


def path_ok(path):
    return isinstance(path, str) and all(IDENT.fullmatch(part) for part in path.split("/"))


def need(ok, message):
    if not ok:
        raise ValueError(message)


def find(nodes, path):
    for part in path.split("/"):
        matches = [node for node in nodes if node["id"] == part]
        need(len(matches) == 1, f"Unknown authored inset: {path}")
        target = matches[0]
        nodes = target.get("children", [])
    need(explicit_box(target), f"Inset needs an explicit integer box: {path}")
    return target


def inset_node(data, node, path):
    if "component" in node:
        return find(data["components"][node["component"]]["nodes"], path)
    return find(node.get("children", []), path)


@dataclass(frozen=True)
class Member:
    scene: str
    layer: str
    column: int
    row: int
    inset: str | None


@dataclass(frozen=True)
class Group:
    name: str
    fields: tuple
    members: tuple
    scenes: tuple


def parse_groups(data):
    groups = data.get("fit_groups", [])
    need(isinstance(groups, list) and len(groups) <= MAX_GROUPS,
         f"fit_groups must contain at most {MAX_GROUPS} groups")
    names = set()
    result = []
    for group in groups:
        name, fields, instances = group["id"], group["shared"], group["instances"]
        need(isinstance(name, str) and IDENT.fullmatch(name) and name not in names,
             "fit_groups IDs must be unique kebab-case")
        names.add(name)
        need(isinstance(fields, list) and bool(fields) and len(set(fields)) == len(fields)
             and all(field in FIELDS for field in fields), f"Invalid shared fields for {name}")
        need(isinstance(instances, list) and 2 <= len(instances) <= MAX_INSTANCES,
             f"{name} needs 2–{MAX_INSTANCES} instances")
        members, visited = [], set()
        for value in instances:
            scene, layer = value["scene"], value["layer"]
            column, row = value.get("column", 0), value.get("row", 0)
            inset = value.get("inset")
            need(path_ok(scene) and "/" not in scene and path_ok(layer), f"Invalid member path for {name}")
            need(all(type(n) is int and 0 <= n <= 8 for n in (column, row)),
                 f"Member grid index outside 0–8 in {name}")
            need(not any(s == scene and (p == layer or p.startswith(layer + "/")
                                        or layer.startswith(p + "/")) for s, p in visited),
                 f"Overlapping member paths in {name}")
            visited.add((scene, layer))
            target = spec_layer(data, scene, layer)
            if set(fields) & {"inset_x", "inset_y"}:
                need(path_ok(inset), f"Every member needs an authored inset path in {name}")
                inset_node(data, target, inset)
            elif inset is not None:
                need(path_ok(inset), f"Invalid inset path in {name}")
                inset_node(data, target, inset)
            members.append(Member(scene, layer, column, row, inset))
        scenes = tuple(sorted({m.scene for m in members}))
        need(len(scenes) <= MAX_SCENES, f"{name} spans more than {MAX_SCENES} scenes")
        result.append(Group(name, tuple(f for f in FIELDS if f in fields), tuple(members), scenes))
    return result


def settings(group, vector):
    fields = dict(zip(group.fields, vector))
    anchors = {
        scene: tuple(vector[len(group.fields)+2*i:len(group.fields)+2*i+2])
        for i, scene in enumerate(group.scenes)
    }
    return fields, anchors


def motion(member, fields, anchors):
    tx, ty = anchors[member.scene]
    return (tx + member.column*fields.get("gap_x", 0),
            ty + member.row*fields.get("gap_y", 0),
            fields.get("width", 0), fields.get("height", 0),
            fields.get("inset_x", 0), fields.get("inset_y", 0))


def translate_box(box, dx, dy, dw=0, dh=0):
    changed = [a+b for a, b in zip(box, (dx, dy, dw, dh))]
    need(changed[2] > 0 and changed[3] > 0, "Candidate collapsed a member's box")
    return changed


def apply_vector(data, group, vector):
    candidate = deepcopy(data)
    fields, anchors = settings(group, vector)
    authored_insets = set()
    for member in group.members:
        root = spec_layer(candidate, member.scene, member.layer)
        dx, dy, dw, dh, ix, iy = motion(member, fields, anchors)
        root["box"] = translate_box(root["box"], dx, dy, dw, dh)
        if member.inset and (ix or iy):
            target = inset_node(candidate, root, member.inset)
            if id(target) not in authored_insets:
                target["box"] = translate_box(target["box"], ix, iy)
                authored_insets.add(id(target))
    return candidate


def contained(box, bounds):
    return all(a >= b for a,b in zip(box[:2], bounds[:2])) and all(
        a <= b for a,b in zip(box[2:], bounds[2:]))


class Crop:
    """Rank transposed painted pixels on a bounded patch; Chromium is the judge."""
    def __init__(self, base, hidden, ref, bbox, padding):
        l, t, r, b = bbox
        self.roi = (max(0, l-padding), max(0, t-padding),
                    min(ref.width, r+padding), min(ref.height, b+padding))
        self.background = hidden.crop(self.roi)
        self.reference = ref.crop(self.roi)
        self.before = error(pixel_delta(base.crop(self.roi), self.reference))
        self.patch = base.crop(bbox)
        self.mask = magnitude(pixel_delta(self.patch, hidden.crop(bbox))).point(
            lambda v: 255 if v else 0)
        self.bbox = bbox
        self.area = self.mask.histogram()[255]

    @lru_cache(maxsize=8192)
    def score(self, dx, dy, dw, dh):
        if not (dx or dy or dw or dh):
            return 0
        l, t, r, b = self.bbox
        box = (l+dx, t+dy, r+dx+dw, b+dy+dh)
        size = box[2]-box[0], box[3]-box[1]
        if min(size) <= 0 or self.area == 0:
            return 10**12
        if not contained(box, self.roi):
            return 10**12
        canvas = self.background.copy()
        patch = self.patch if size == self.patch.size else self.patch.resize(size, Image.Resampling.BILINEAR)
        mask = self.mask if size == self.mask.size else self.mask.resize(size, Image.Resampling.BILINEAR)
        canvas.paste(patch, (box[0]-self.roi[0], box[1]-self.roi[1]), mask)
        return error(pixel_delta(canvas, self.reference))-self.before


def beam_candidates(group, crops):
    """Eliminate per-view anchors cheaply before ranking shared geometry."""
    grouped = {s: [x for x in crops if x[0].scene == s] for s in group.scenes}
    dimensions = len(group.fields)
    zero = (0,)*dimensions
    scores = {}

    @lru_cache(maxsize=16384)
    def score(scene, params, dx, dy):
        fields = dict(zip(group.fields, params))
        anchor = {scene: (dx, dy)}
        loss = 0
        for member, body, inset in grouped[scene]:
            x,y,w,h,ix,iy = motion(member, fields, anchor)
            loss += body.score(x,y,w,h)
            if inset:
                loss += inset.score(ix,iy,0,0)
        return loss

    def anchor(scene, params):
        def rank(x,y):
            return score(scene, params, x, y), abs(x)+abs(y), x, y
        # A coarse grid plus fine neighborhood keeps 1 px changes searchable.
        coarse = range(-RADIUS,RADIUS+1,2)
        _,_,x,y = min(rank(x,y) for x in coarse for y in coarse)
        return min(rank(x+dx,y+dy) for dx in (-1,0,1) for dy in (-1,0,1)
                   if max(abs(x+dx),abs(y+dy)) <= RADIUS)

    def add(params):
        if len(scores) >= MAX_PROXY or params in scores or max(map(abs, params)) > RADIUS:
            return
        placements = [anchor(scene, params) for scene in group.scenes]
        offsets = tuple(v for a in placements for v in a[2:])
        vector = params+offsets
        scores[params] = (sum(a[0] for a in placements), sum(map(abs,vector)), vector)

    add(zero)
    for offsets in [(-4,-2,-1,1,2,4), (-2,-1,1,2), *[(-1,1)]*5]:
        for _, _, best in sorted(scores.values())[:BEAM]:
            start = best[:dimensions]
            for i in range(dimensions):
                for step in offsets:
                    params = list(start)
                    params[i] += step
                    add(tuple(params))
    coupled = [vector for _,_,vector in sorted(scores.values()) if any(vector)]
    # The affine proxy can't model CSS stretching; always verify the smallest
    # straight shared moves as well as the coupled predictions.
    independent = [tuple(step if j==i else 0 for j in range(dimensions))+(0,)*(2*len(group.scenes))
                   for i in range(dimensions) for step in (-1,1)]
    candidates = list(dict.fromkeys(coupled[:CHROMIUM_FINALISTS-len(independent)]+independent+coupled))
    return candidates[:CHROMIUM_FINALISTS], len(scores)


def bits(image):
    return hashlib.sha256(image.tobytes()).hexdigest()


class View:
    def __init__(self, stack, chromium, kit, view, scene, members, *, proxy):
        self.reference = read_rgb(kit / view["reference"])
        self.before = read_rgb(kit / view["render"])
        self.page, self.snap = stack.enter_context(scene_capture(chromium, kit, scene, self.reference))
        need(bits(self.snap()) == bits(self.before), f"Unstable baseline in {scene}")
        self.members = members
        self.roots = [m.layer for m in members]
        self.paths = set(self.roots + [m.layer+"/"+m.inset for m in members if m.inset])
        self.origin = self.page.evaluate("""paths => Object.fromEntries(paths.map(path => {
            const n = document.querySelector('[data-layer="'+path+'"]');
            if (!n) throw new Error('Missing layout layer '+path);
            return [path, {css:n.getAttribute('style'), box:
                ['left','top','width','height'].map(k => n.style[k])}];
        }))""", sorted(self.paths))
        need(all(re.fullmatch(r"-?\d+px", p) for item in self.origin.values() for p in item["box"]),
             "Shared fitting requires authored CSS pixel boxes")
        self.unaffected = self.neighbors()
        self.crops = []
        if proxy:
            for m in members:
                self.crops.append((m, self.make_crop(m.layer, 8+(1+max(m.column,m.row))*RADIUS),
                                   self.make_crop(m.layer+"/"+m.inset, 12) if m.inset else None))
        self.hide(self.roots)
        self.hidden = self.snap()
        self.reset()
        delta = pixel_delta(self.before, self.reference)
        self.before_error = error(delta)
        self.before_changed = self.reference.width*self.reference.height-magnitude(delta).histogram()[0]

    def neighbors(self):
        return self.page.evaluate("""roots => [...document.querySelectorAll('[data-layer]')]
            .filter(n => !roots.some(p => n.dataset.layer === p || n.dataset.layer.startsWith(p+'/')))
            .map(n => [n.dataset.layer, ...['x','y','width','height'].map(k => n.getBoundingClientRect()[k])])""",
                                  self.roots)

    def hide(self, paths):
        self.page.evaluate("""paths => paths.forEach(p =>
            document.querySelector('[data-layer="'+p+'"]').style.opacity = '0')""", paths)

    def reset(self):
        self.page.evaluate("""origin => Object.entries(origin).forEach(([p,o]) =>
            document.querySelector('[data-layer="'+p+'"]').setAttribute('style',o.css))""", self.origin)

    def make_crop(self, path, padding):
        self.hide([path])
        hidden = self.snap()
        self.reset()
        box = magnitude(pixel_delta(self.before, hidden)).getbbox()
        need(box is not None, f"Shared member does not paint any pixels: {path}")
        return Crop(self.before, hidden, self.reference, box, padding)

    def inspect(self, fields, anchors):
        offsets = {}
        for m in self.members:
            dx, dy, dw, dh, ix, iy = motion(m, fields, anchors)
            offsets[m.layer] = dx, dy, dw, dh
            if m.inset:
                offsets[m.layer+"/"+m.inset] = ix, iy, 0, 0
        if not any(any(offset) for offset in offsets.values()):
            return 0, 0, bits(self.before)
        updates = {}
        try:
            for path, shift in offsets.items():
                updates[path] = translate_box([int(v[:-2]) for v in self.origin[path]["box"]], *shift)
        except ValueError:
            return None
        try:
            self.page.evaluate("""updates => Object.entries(updates).forEach(([p,box]) => {
                const s = document.querySelector('[data-layer="'+p+'"]').style;
                ['left','top','width','height'].forEach((k,i) => s[k] = box[i]+'px');
            })""", updates)
            if self.neighbors() != self.unaffected:
                return None
            after = self.snap()
            delta = pixel_delta(after, self.reference)
            residual = error(delta)
            changed = self.reference.width*self.reference.height-magnitude(delta).histogram()[0]
            if residual > self.before_error or changed > self.before_changed:
                return None
            self.hide(self.roots)
            if collateral(self.before, after, self.hidden, self.snap()):
                return None
            return residual-self.before_error, changed-self.before_changed, bits(after)
        finally:
            self.reset()


def search(kit, proof, group, browser):
    affected = [(key, key.split("/",1)[0], view) for key,view in proof["views"].items()
                if key.split("/",1)[0] in group.scenes]
    need(len(affected) <= 8 and all(v["has_reference"] for _,_,v in affected),
         "Shared fit supports up to 8 reference-backed fixed captures per group")
    try:
        with sync_playwright() as pw, pw.chromium.launch(executable_path=browser) as chromium, ExitStack() as stack:
            contexts = {
                k: View(stack, chromium, kit, v, s, [m for m in group.members if m.scene == s],
                        proxy=k.endswith("/native"))
                for k,s,v in affected
            }
            vectors, proxy_count = beam_candidates(group, [c for view in contexts.values() for c in view.crops])
            accepted = []
            checks = 0
            for vector in vectors:
                fields, anchors = settings(group, vector)
                results = {}
                for key, view in contexts.items():
                    checks += 1
                    inspected = view.inspect(fields, anchors)
                    if inspected is None:
                        break
                    results[key] = inspected
                if len(results) != len(contexts):
                    continue
                gain = sum(x[0] for x in results.values())
                if gain < 0:
                    accepted.append((gain, sum(x[1] for x in results.values()), sum(map(abs, vector)), vector,
                                     {key: x[2] for key, x in results.items()}))
    finally:
        Crop.score.cache_clear()
    return sorted(accepted), {"proxy_candidates": proxy_count, "chromium_candidates": len(vectors),
                              "chromium_scene_checks": checks}


def verify_rebuild(previous, old_kit, candidate, new_kit, hashes, group):
    # A reusable definition may be instantiated somewhere not declared in the
    # group. Catch it even when the unintended copy doesn't paint visible pixels.
    allowed = {}
    for member in group.members:
        paths = allowed.setdefault(member.scene, set())
        paths.add(member.layer)
        if member.inset:
            paths.add(member.layer+"/"+member.inset)

    def structure(kit):
        manifest = json.loads((kit/"manifest.json").read_text(encoding="utf-8"))
        # Definitions intentionally change once; their expanded instances must
        # stay identical except for their allowed boxes.
        manifest.pop("components", None)
        def strip(nodes, paths, prefix=""):
            for node in nodes:
                path = prefix+node["id"]
                if path in paths:
                    node.pop("box", None)
                strip(node.get("children", []), paths, path+"/")
        for scene in manifest["scenes"]:
            strip(scene["layers"], allowed.get(scene["id"], ()))
        return manifest

    need(structure(old_kit) == structure(new_kit), "Shared candidate changed an undeclared layer or resource")
    for key, old in previous["views"].items():
        expected = hashes.get(key) or bits(read_rgb(old_kit / old["render"]))
        need(bits(read_rgb(new_kit / candidate["views"][key]["render"])) == expected,
             f"Rebuilt candidate changed an unapproved capture: {key}")
