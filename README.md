# Scene from screenshots

Prepare a **reusable webpage kit and review demo** from one or more screenshots.
No original page or source code is required. The model decides what belongs
on each layer; checked-in tooling turns that spec into reproducible files.

## Install

Requires Python 3.10+ and network access to PyPI and the Playwright browser CDN.
From a clone:

```sh
python3 skills/scene-from-screenshots/scripts/install.py
```

The installer prints the full command prefix for `kit.py`. It creates an isolated
environment inside the skill by default; no administrator access, account, API
key, or global package install is needed. Use `--venv /your/path` to choose another
location. Windows: invoke the installer with `py -3` and use the printed
`Scripts\python.exe` path. On minimal Linux, install your distribution's venv
and Chromium system libraries first (Playwright documents
[`install-deps chromium`](https://playwright.dev/python/docs/browsers#install-system-dependencies)).
If the CDN is blocked or Chromium is already available, pass
`--browser /path/to/chromium` to the installer and use its printed command
prefix for an explicit local browser. Run that command with `doctor` to verify it.

To make the skill discoverable in a compatible coding agent, add
`--skills-dir /path/to/agent/skills` (for example
`${CODEX_HOME:-$HOME/.codex}/skills`). Restart the agent or start a new session to
find `scene-from-screenshots`. No copy is needed when running directly from the
repo. Keep the environment at the path printed by the installer, or rerun the installer from a copied skill to make it self-contained. The old `scene-destruct` entry in this repo points at the same workflow.

## Build and hand off

Using the prefix printed by the installer (represented as `KIT` below):

```text
KIT doctor
KIT trial project/scene.json output/trial
KIT build project/scene.json output/kit
KIT build project/scene.json output/review-2 --baseline output/kit/proof.json
KIT preview output/review-2 output/review.html
KIT archive output/review-2 output/review-2.zip
```

Repeat the trial command after editing the spec. It keeps the best checked kit and offline preview, reports the worst image regions, and stops after four attempts.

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
