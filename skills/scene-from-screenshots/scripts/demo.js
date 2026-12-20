"use strict";
const {manifest, proof, pages, files} = JSON.parse(document.getElementById("kit-data").textContent);
const by = id => document.getElementById(id);
by("delivery").hidden = proof.delivery?.status !== "draft";
const url = path => files?.[path] || path;
const sceneAsset = path => files?.[path] || "../" + path;
const select = by("scene"), frame = by("frame"), preview = by("preview");
const layer = by("layers"), capture = by("capture"), ui = by("ui"), settingOnly = by("setting-only");
const swaps = new Map(), edits = new Map();
let scene, timer, replay = null;
const make = (tag, text) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
};
const option = (parent, value, label) => {
  const node = make("option", label);
  node.value = value;
  parent.append(node);
};
const liveText = node => node?.querySelector("[data-live-label]") || node;
const nodes = () => [...(frame.contentDocument?.querySelectorAll("[data-layer]") || [])];
function stop() {
  clearInterval(timer);
  replay = null;
}
function draw() {
  const list = nodes();
  const isolated = layer.value;
  const frameDoc = frame.contentDocument;
  if (!frameDoc) return;
  const main = frameDoc.querySelector(".scene");
  const setting = settingOnly.checked ? scene.separation?.setting : null;
  if (main) {
    if (!setting && (isolated || replay !== null)) main.style.setProperty("background", "transparent", "important");
    else main.style.background = main.dataset.originalFill || "";
  }
  for (const [i, node] of list.entries()) {
    const key = node.dataset.layer;
    const asset = node.dataset.asset;
    const hidden = setting ? key !== setting && !key.startsWith(setting + "/") :
      replay !== null ? i >= replay : isolated ? !(key === isolated || key.startsWith(isolated + "/")) :
      ui.checked && node.dataset.role === "ui";
    if (setting) node.style.setProperty("visibility", hidden ? "hidden" : "visible", "important");
    else node.style.visibility = hidden ? "hidden" : isolated ? "visible" : "";
    if (asset) {
      const file = manifest.assets[asset].variants[swaps.get(asset) || node.dataset.variant].file;
      bindAsset(node, sceneAsset(file));
    }
    const original = node.dataset.originalText;
    if (original !== undefined) liveText(node).textContent = edits.get(scene.id + "/" + key) ?? original;
  }
}
function resize() {
  if (!scene) return;
  const [nativeW, nativeH] = scene.size;
  const fixed = scene.layout === "fixed";
  const target = by("viewport").value === "390" ? 390 : nativeW;
  const width = fixed ? nativeW : target;
  const scale = Math.min(1, target / width, preview.clientWidth / width);
  const height = fixed ? nativeH : Math.max(nativeH, frame.contentDocument?.querySelector(".scene")?.scrollHeight || 0);
  frame.style.width = width + "px";
  frame.style.height = height + "px";
  frame.style.transform = "scale(" + scale + ")";
  frame.style.marginLeft = Math.max(0, (preview.clientWidth - width * scale) / 2) + "px";
  preview.style.height = Math.ceil(height * scale) + "px";
  by("status").textContent = fixed ? "Fixed scene, scaled in the preview. Native pixels are checked separately." :
    "Responsive assembly at " + target + " CSS px. The preview may scale to fit this panel.";
}
function link(path, text) {
  const a = make("a", text);
  a.href = url(path);
  if (files || location.protocol !== "file:") a.download = path.split("/").pop();
  else { a.target = "_blank"; a.rel = "noopener"; }
  return a;
}
function showCapture() {
  const data = proof.views[capture.value];
  by("proof").replaceChildren();
  if (!data) return;
  const resolution = data.size.join(" × ");
  by("score").textContent = data.has_reference ?
    resolution + " · mean RGB error " + data.rgb_mae + " / 255 · " + data.changed_pixels +
    " changed pixels (" + data.changed_percent + "%) · " + data.gt24_pixels +
    " above 24 channel levels" + (data.pixel_perfect ? " · exact match" : "") :
    resolution + " · browser render only; no reference was supplied for this view.";
  for (const [key, name] of [["reference","Reference"],["render","Assembly"],["difference","Difference (4× intensity)"]]) {
    if (!data[key]) continue;
    const item = make("figure");
    item.className = "card";
    const img = make("img"); img.src = url(data[key]); img.alt = name;
    item.append(make("figcaption", name), img, link(data[key], "Download PNG"));
    by("proof").append(item);
  }
}
function load() {
  stop();
  scene = manifest.scenes.find(s => s.id === select.value);
  settingOnly.checked = false;
  by("setting-control").hidden = !scene.separation;
  layer.replaceChildren(); option(layer, "", "All layers");
  capture.replaceChildren();
  for (const key of Object.keys(proof.views).filter(k => k.startsWith(scene.id + "/"))) {
    option(capture, key, key.split("/")[1]);
  }
  showCapture();
  by("edit-label").hidden = true;
  const evidence = by("ownership");
  evidence.replaceChildren();
  const ownership = proof.ownership?.[scene.id];
  if (!ownership && proof.delivery?.missing_ownership.includes(scene.id)) {
    evidence.append(make("p", "Missing setting-only and foreground ownership proof for " + scene.title + "."));
  }
  if (ownership) {
    for (const reason of ownership.findings) evidence.append(make("p", reason));
    for (const family of ownership.families) {
      for (const reason of family.findings) evidence.append(make("p", family.id + ": " + reason));
    }
    for (const [label, path] of [["Setting only", ownership.setting.render],["Inferred areas", ownership.setting.inferred]]) {
      if (!path) continue;
      const item = make("figure"); item.className = "card";
      const image = make("img"); image.alt = label; image.src = url(path);
      item.append(make("figcaption", label), image, link(path, "Download PNG"));
      evidence.append(item);
    }
    for (const path of ownership.files) {
      if (path === ownership.setting.render || path === ownership.setting.inferred) continue;
      evidence.append(link(path, path.split("/").pop()));
    }
  }
  const assembly = by("open-scene");
  let page = pages[scene.id];
  if (files) {
    assembly.href = "data:text/html;charset=utf-8," + encodeURIComponent(page);
    assembly.download = scene.id + "-preview.html";
    assembly.textContent = "Download assembly preview ↓";
  } else {
    assembly.href = "scenes/" + scene.id + ".html";
    // With srcdoc, file:// users can inspect layers without fetch or server setup.
    const base = make("base"); base.href = new URL("scenes/", location.href).href;
    page = page.replace(/<meta charset="utf-8">/, "<meta charset=\"utf-8\">" + base.outerHTML);
  }
  frame.srcdoc = page;
  resize();
}
frame.addEventListener("load", () => {
  const main = frame.contentDocument?.querySelector(".scene");
  if (main) main.dataset.originalFill = main.style.background;
  for (const node of nodes()) {
    const name = node.dataset.layer;
    option(layer, name, name + (node.dataset.asset ? " · " + node.dataset.asset : ""));
    if (["text", "button"].includes(node.dataset.kind)) node.dataset.originalText = liveText(node).textContent;
  }
  draw();
  requestAnimationFrame(resize);
});
by("title").textContent = manifest.title;
if (files) {
  for (const name of ["manifest.json", "proof.json"]) {
    const a = document.querySelector('a[href="' + name + '"]');
    a.href = url(name); a.download = name;
  }
}
for (const s of manifest.scenes) option(select, s.id, s.title);
for (const [id, asset] of Object.entries(manifest.assets)) {
  const card = make("article"); card.className = "card";
  const matte = make("div"); matte.className = "swatch";
  const img = make("img"); img.alt = id + " asset preview";
  const variants = make("select"); variants.setAttribute("aria-label", id + " variant");
  const save = link("", "Download asset");
  const details = make("p");
  const summary = asset.role + " · " + (asset.instances || 0) + " placement(s)";
  const update = () => {
    const variant = asset.variants[variants.value];
    img.src = save.href = url(variant.file);
    if (files || location.protocol !== "file:") save.download = variant.file.split("/").pop();
    details.textContent = summary + " · " + variant.size.join(" × ") + (variant.alpha ? " · transparent" : "");
  };
  for (const key of Object.keys(asset.variants)) option(variants, key, key);
  matte.append(img);
  const controls = make("div"); controls.className = "asset-controls";
  if (variants.options.length > 1) controls.append(variants);
  controls.append(save);
  card.append(make("strong", id), details, matte, controls);
  if (asset.notes) card.append(make("p", asset.notes));
  if (variants.options.length > 1) {
    const apply = make("button", "Swap in scene"); apply.type = "button";
    apply.onclick = () => { swaps.set(id, variants.value); draw(); };
    controls.append(apply);
  }
  variants.onchange = update;
  update();
  by("assets").append(card);
}
for (const [name, font] of Object.entries(manifest.fonts)) {
  const card = make("article"); card.className = "card";
  card.append(make("strong", name), make("p", "Bundled font · " + font.weight),
    link(font.file, "Download font"), make("br"), link(font.license, "License"));
  by("assets").append(card);
}
for (const note of manifest.notes) by("notes").append(make("li", note));
select.onchange = load;
capture.onchange = showCapture;
settingOnly.onchange = () => { stop(); draw(); };
ui.onchange = () => {
  stop(); layer.value = ""; by("edit-label").hidden = true; draw();
};
by("matte").onchange = e => {
  preview.dataset.matte = by("assets").dataset.matte = e.target.value;
};
layer.onchange = () => {
  stop(); ui.checked = false;
  const node = nodes().find(n => n.dataset.layer === layer.value);
  by("edit-label").hidden = node?.dataset.originalText === undefined;
  by("edit").value = liveText(node)?.textContent || "";
  draw();
};
by("edit").oninput = e => { edits.set(scene.id + "/" + layer.value, e.target.value); draw(); };
by("viewport").onchange = () => { resize(); requestAnimationFrame(resize); };
by("reset").onclick = () => { swaps.clear(); edits.clear(); ui.checked = false; load(); };
by("replay").onclick = () => {
  stop(); layer.value = ""; by("edit-label").hidden = true; ui.checked = false;
  const total = nodes().length;
  replay = 0; draw();
  timer = setInterval(() => {
    if (++replay >= total) stop();
    draw();
  }, 180);
};
new ResizeObserver(resize).observe(preview);
load();
