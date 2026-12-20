# Scene from screenshots

**Using Codex, Cursor, or Claude Code?** Start with [INSTALL.md](INSTALL.md) and attach your original screenshots.

Prepare a **reusable webpage kit and review demo** from one or more screenshots.
No original page or source code is required. The model decides what belongs
on each layer; checked-in tooling turns that spec into reproducible files.

## Install from a terminal (no Codex required)

1. Install [Python 3.10+](https://www.python.org/downloads/), then download and
   extract this repository's ZIP or clone it with Git. Open a terminal in the
   extracted folder. Git is not needed for a ZIP download.
2. Run the installer:

   ```sh
   python3 skills/scene-from-screenshots/scripts/install.py
   ```

   On Windows, open PowerShell and use `py -3` in place of `python3`.
   Installation needs network
   access to PyPI and the Playwright browser CDN. The installer uses a private
   Python environment and downloads only headless Chromium; it does not
   require an API key, account, agent SDK, or global Python packages.
3. Copy the printed **First check** line into your terminal and run it. The
   printed **Scene kit command** is your launcher; substitute that command
   for `KIT` in the examples below. You don't need to activate the environment
   or change your PATH.

On macOS and Linux, the default launcher is
`skills/scene-from-screenshots/.venv/bin/scene-kit`.
On Windows the installer prints the Python command instead; Windows isn't
covered by this repository's CI.
On Debian/Ubuntu, install your distribution's `python3-venv` package if Python
cannot create an environment. A minimal Linux image may also need Chromium
system libraries before installation; see
[Playwright's Linux dependency instructions](https://playwright.dev/python/docs/browsers#install-system-dependencies).
Those distribution-level packages may require administrator access.

To update or repair, rerun the installer in the same repository with the same
options. To uninstall the default installation, remove
`skills/scene-from-screenshots/.venv`; leave generated kits wherever you saved
them. Installation does not edit your shell config. Use `--venv /your/path`
to install elsewhere; remove that environment instead if you dedicated it to
this tool.

For a custom discovery folder, use `--skills-dir /path/to/agent/skills`.
It leaves existing copies untouched. The old `scene-destruct` entry points
at the same workflow.

### Browser troubleshooting

If Playwright's download fails, rerun the same installer with
`--browser "/absolute/path/to/chromium"` using a compatible local executable.
If none is installed and downloads are allowed, use the four-part version
printed by Playwright. In Google's
[Chrome for Testing manifest](https://github.com/GoogleChromeLabs/chrome-for-testing#json-api-endpoints)
at `https://googlechromelabs.github.io/chrome-for-testing/VERSION.json`, choose
the Chrome Headless Shell for your OS and CPU. Download the listed ZIP to
scratch, unpack it, check `--version`, then retry with `--browser`. Report any
remaining setup error separately from missing screenshots. Python dependencies
still need PyPI on a fresh install.

## First offline demo

Save the following as `first-scene.json` in the repository folder:

```json
{
  "version": 1,
  "title": "First scene",
  "scenes": [{
    "id": "hello",
    "size": [320, 152],
    "background": "#eef3fc",
    "nodes": [{
      "id": "greeting",
      "kind": "text",
      "tag": "h1",
      "text": "Hello, scene kit!",
      "box": [16, 24, 288, 70]
    }]
  }]
}
```

Using the launcher printed after installation:

```text
KIT build first-scene.json first-kit
KIT preview first-kit first-review.html
```

Open `first-review.html` in Chromium and try editing the greeting in the review
controls. No network is needed for building this demo or opening the preview.
This layout-only example has no reference image, so it displays no similarity
score. For a screenshot-backed project, add your reference and describe the
layers in the [scene spec](skills/scene-from-screenshots/references/runtime.md).
The CLI assembles and verifies that spec; it does not invent the spec from an
arbitrary screenshot by itself.

## Recover missing art from a registered screenshot

With a reference and editable draft described in the scene spec, use:

```text
KIT trial scene.json residual-review --graphic-fit
```

The trial searches for detached art next to live labels and inside existing
`role: "decoration"` groups. A coarse `residual_regions` intent window can
identify another decorative surface; there is no need to cut a mask by hand.
The runtime extracts reusable assets and checks the resulting Chromium diff;
ambiguous, clipped, or text-like evidence is left unresolved. It never uses the
original page or source assets. See the [runtime reference](skills/scene-from-screenshots/references/runtime.md)
for parameters and black/white proof.

## Build and hand off

Using the prefix printed by the installer (represented as `KIT` below):

```text
KIT doctor
KIT build project/scene.json output/kit
KIT trial project/scene.json output/trial --auto-fit
KIT preview output/kit output/review.html
KIT archive output/kit output/kit.zip --draft
```

Read `output/trial/trial.json` for the accepted kit and verified offline preview.
Pass `--auto-fit` to try up to three deterministic alignment improvements after
the baseline, with the original spec untouched. For declared repeated components, use
`KIT trial project/scene.json output/shared --shared-fit` instead. It fits shared
size, spacing and text placement with independent fixed-scene anchors; it
keeps only verified gains and never rewrites the input spec. For stalled labels and
unexplained nearby spacing, `KIT trial SPEC SESSION --graphic-fit` can recover
isolated graphics while retaining editable words and verified offline delivery. For live
typography, `KIT trial SPEC SESSION --type-fit` compares licensed bundled
faces and weights with size, leading, letter spacing, word spacing and
baseline changes without changing words or outer geometry. Combine `--type-fit --graphic-fit` to fit text first.

Open the output's **`index.html`** in Chromium, or serve the folder with
`python -m http.server --directory output/kit --bind 127.0.0.1`. Its interactive
demo has scene selection, isolated layers, UI-off, black/white mattes, swaps,
live-text edits, replay, and reference/assembly/diff views. The standalone
`scenes/*.html` pages, `assets/`, `fonts/`, and `manifest.json` are the actual
handoff. The demo does not need the installer, Python, an account, or network
access after build. Use `preview` for one self-contained review HTML with working downloads; the kit still carries the reusable files. The output includes reference screenshots for review:
do not put it on a public host without checking the right to share them.

See the [spec and test workflow](skills/scene-from-screenshots/references/runtime.md)
and [canonical skill](skills/scene-from-screenshots/SKILL.md).
