"""Bound the authoring loop and preserve the best comparable kit."""
import json
import os
from pathlib import Path
import tempfile

from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright


MAX_ATTEMPTS = 4


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def hotspots(out, view):
    """Rank the six most different regions using native coordinates."""
    with Image.open(out / view["reference"]) as a, Image.open(out / view["render"]) as b:
        delta = ImageChops.difference(a.convert("RGB"), b.convert("RGB"))
    w, h = delta.size
    nx, ny = min(8, w), min(5, h)
    cells = []
    for row in range(ny):
        for col in range(nx):
            x0, x1 = col*w//nx, (col+1)*w//nx
            y0, y1 = row*h//ny, (row+1)*h//ny
            hist = delta.crop((x0, y0, x1, y1)).histogram()
            error = sum((i % 256)*n for i, n in enumerate(hist)) / (3*(x1-x0)*(y1-y0))
            cells.append({"box": [x0, y0, x1-x0, y1-y0], "rgb_mae": round(error, 2)})
    return sorted(cells, key=lambda cell: cell["rgb_mae"], reverse=True)[:6]


def score(proof, out):
    return {key: {"rgb_mae": view["rgb_mae"], "changed_pixels": view["changed_pixels"],
                  "hotspots_by_mae": hotspots(out, view)}
            for key, view in proof["views"].items() if view["has_reference"]}


def verify_preview(path, scenes, executable):
    with sync_playwright() as pw, pw.chromium.launch(executable_path=executable) as browser:
        page = browser.new_page(viewport={"width": 390, "height": 800})
        page_errors, remote_requests = [], []
        page.on("pageerror", lambda error: page_errors.append(str(error)))

        def block_network(route):
            remote_requests.append(route.request.url)
            route.abort()

        page.route("http*://**", block_network)
        page.goto(path.as_uri(), timeout=30000)
        page.locator("#viewport").select_option("390", timeout=8000)
        frame = page.frame_locator("#frame")
        for scene in scenes:
            page.locator("#scene").select_option(scene["id"], timeout=8000)
            frame.locator("main.scene").wait_for(timeout=8000)
            # Wait for the selected srcdoc and its layer list to settle.
            page.wait_for_function("""({id, topLevel}) => {
              const scene = document.querySelector('#frame').contentDocument;
              return scene?.querySelector('main.scene')?.dataset.scene === id
                && document.querySelectorAll('#layers option').length > topLevel;
            }""", arg={"id": scene["id"], "topLevel": len(scene["layers"])}, timeout=8000)
            frame.locator("img").evaluate_all("imgs => Promise.all(imgs.map(img => img.decode()))")
            if page.evaluate("document.documentElement.scrollWidth") > 390:
                raise ValueError(f"Demo overflows at 390px for {scene['id']}")
        with page.expect_download(timeout=8000) as pending:
            page.get_by_role("link", name="Manifest ↓").click(timeout=8000)
        if remote_requests or page_errors or read_json(Path(pending.value.path()))["version"] != 1:
            raise ValueError("Offline demo did not load cleanly or deliver its manifest")


def run_trial(spec, session, browser, *, build, gate, preview, verify=None, after_preview=None, allow_equal=False):
    session.mkdir(parents=True, exist_ok=True)
    state_path = session / "trial.json"
    state = read_json(state_path) if state_path.exists() else {"attempts": [], "accepted": None}
    if len(state["attempts"]) >= MAX_ATTEMPTS:
        raise ValueError(f"Trial budget exhausted. Use the accepted result recorded in {state_path}")
    attempt = session / f"attempt-{len(state['attempts'])+1}"
    attempt.mkdir()
    kit = attempt / "kit"
    review = {"kit": str(kit.relative_to(session)), "decision": "rejected"}
    try:
        manifest, proof = build(spec, kit, browser)
        review["reference_views"] = score(proof, kit)
        if any(f"{scene['id']}/native" not in review["reference_views"] for scene in manifest["scenes"]):
            raise ValueError("A trial needs a native screenshot for every scene")
        if state["accepted"]:
            previous = read_json(session / state["accepted"]["kit"] / "proof.json")
            old = {key for key, view in previous["views"].items() if view["has_reference"]}
            if old != set(review["reference_views"]):
                raise ValueError("Reference views changed during the trial")
            gate(proof, previous)
            if not allow_equal and not any(proof["views"][key][metric] < previous["views"][key][metric]
                       for key in old for metric in ("rgb_mae", "changed_pixels")):
                review["decision"] = "unchanged"
                raise ValueError("No accuracy gain; keeping the accepted kit")
        if verify:
            verify(kit, proof)
        artifact = attempt / "review.html"
        artifact.write_text(preview(manifest, proof, kit, standalone=True), encoding="utf-8")
        verify_preview(artifact, manifest["scenes"], browser)
        if after_preview:
            after_preview(kit, proof)
        review.update(decision="accepted", preview=str(artifact.relative_to(session)))
        state["accepted"] = {"kit": review["kit"], "preview": review["preview"]}
    except Exception as error:
        # Keep the last accepted kit even if authoring or browser checks failed.
        review["reason"] = str(error).splitlines()[0]
    state["attempts"].append(review)
    state["remaining"] = MAX_ATTEMPTS - len(state["attempts"])
    save_state(session, state)
    return state


def save_state(session, state):
    with tempfile.TemporaryDirectory(dir=session) as staging:
        path = Path(staging) / "trial.json"
        path.write_text(json.dumps(state, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        path.replace(session / "trial.json")


def run_auto_trial(spec, session, browser, *, build, gate, preview, fit):
    """Use one unchanged baseline and at most three mechanical fitting passes."""
    if session.exists() and any(session.iterdir()):
        raise ValueError("Choose a new or empty session directory for --auto-fit")
    state = run_trial(spec, session, browser, build=build, gate=gate, preview=preview)
    current = spec
    activity = {"input": spec.name, "accepted_spec": current.name if state["accepted"] else None,
                "passes": [], "stop": "Baseline preview rejected"}
    if state["accepted"]:
        while state["remaining"]:
            accepted_view = state["attempts"][-1]["reference_views"]
            if all(view["changed_pixels"] == 0 for view in accepted_view.values()):
                activity["stop"] = "Exact reference match"
                break
            # The next spec must be beside the input so every asset remains relative.
            fd, name = tempfile.mkstemp(dir=spec.parent, prefix="fitted-", suffix=".json")
            os.close(fd)
            output = Path(name)
            output.unlink()
            try:
                result = fit(current, output)
            except ValueError as exc:
                activity["stop"] = str(exc)
                break
            if result["decision"] != "improved":
                activity["passes"].append(result)
                activity["stop"] = result["reason"]
                break
            state = run_trial(output, session, browser, build=build, gate=gate, preview=preview)
            result["output"] = output.name
            review = state["attempts"][-1]
            result["trial_decision"] = review["decision"]
            activity["passes"].append(result)
            if review["decision"] != "accepted":
                output.unlink()
                activity["stop"] = review["reason"]
                break
            current = output
            exact = all(view["changed_pixels"] == 0 for view in review["reference_views"].values())
            activity["accepted_spec"] = current.name
            activity["stop"] = ("Exact reference match" if exact else
                                "Trial budget exhausted" if not state["remaining"] else None)
            state["automatic_fit"] = activity
            save_state(session, state)
    state["automatic_fit"] = activity
    save_state(session, state)
    return state
