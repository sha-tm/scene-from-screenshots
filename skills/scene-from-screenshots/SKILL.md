---
name: scene-from-screenshots
description: Turn screenshots into a reusable web resource kit and an interactive review demo; supports screenshot-only webpage and game UI reconstruction.
---

Deliver a usable kit and a demo, not just a matching image. Screenshots alone must suffice. Do not inspect the original page, DOM, or CSS in screenshot-only mode. Use extra files only if the requester supplies them for this build.

1. Read [runtime.md](references/runtime.md). Run the provided installer and doctor; reuse the runtime, never rewrite its extraction, rendering, proof, or demo code.
2. Author the scene spec: register native references, separate paint-order layers, keep text live and bundle licensed fonts. Define shared components and slots once; bind nested/scaled art to one asset ID. Prefer responsive CSS for webpages and fixed stages for scene art. Use the fewest useful slices. Never ship a flattened reference as the scene. Flag inferred or hidden pixels.
3. Build, inspect the assembled demo and its diff, then isolate cutouts on black and white. Run `KIT trial SPEC SESSION --auto-fit` for unattended fixed-layer alignment, best-build retention and offline demo verification. Use `--shared-fit` instead for declared repeated fixed components (size, gaps, text inset and scene anchors). Use manual trials for remaining art/layout edits; stop when exact, after two failures to improve, or after four trial attempts. Test an asset swap, text edit, and replay/reset; inspect unintended changes. Iterate against the same Chromium DPR1 baseline. Only zero changed pixels is pixel-perfect; distinguish tested widths from guesses.
4. Give the requester the demo and usable files (assembly, assets, fonts, manifest, proof). Lead with what they can inspect or swap and disclose approximations. Verify the delivery opens; do not publish their references publicly without approval.
