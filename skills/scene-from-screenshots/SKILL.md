---
name: scene-from-screenshots
description: Rebuild screenshots as swappable components with browser pixel-diff proof.
---

## Register and measure

1. Inventory screenshots, resources, fonts, and overrides. Record each scene’s assets and values. Align fixed landmarks across inputs. Record native dimensions, crop, and screenshot-to-frame dx/dy/scale.
2. Render each scene as a flattened rebuild before splitting and keep the best as baseline. Keep capture settings identical across comparisons. Capture at native resolution, DPR 1.

## Build replaceable parts

1. Use supplied resources first. Carve missing shared assets once. Isolate characters and props on transparency with anti-aliased alpha edges; check cutouts on light and dark fills. Recover exposed backdrop pixels from matching views; where none exists, synthesize and flag them.
2. Bind every appearance of a character or prop, including nested copies, to one asset ID. Store different drawings of it as variants under that ID, so a swap through the shared binding replaces every variant. Store scale, position, and clip per instance.
3. Define each repeated component once. Bind icon, value, editable label, and state slots per instance. Select variants by state. Expose toggles and swaps for backdrops, instances, and text.
4. Render in paint order with fixed-size HTML, CSS, JavaScript, and matching fonts; without matching fonts, keep text as image slots. Keep glow and shadow with their owner. Nine-slice stretchable frames and ribbons; verify by stretching and checking fixed corners and borders. Use lossless PNG or WebP for exact layers.
5. Write one compact `manifest.json` with component groups, slots, variants, asset paths, scene bindings, registration, and slice insets.

## Verify and deliver

1. Assert original bindings. After each split, diff the settled scene against its reference at zero tolerance. Report baseline/current changed pixels and percentages per scene and part. Mark blended overlaps as composite.
2. If a split increases mismatches, recover that part’s source pixels and retest. Require each part and scene to match or beat baseline. Link diff PNGs. Reserve pixel-perfect claims for zero mismatches.
3. Exchange backdrops, shared artwork, and one repeated instance separately. Verify every variant and scaled copy updates, edges stay clean, and unrelated slots keep their data. Restore originals and repeat diffs.
4. Judge reuse by drawing every scene from one definition per shared part and diffing against each reference; report differences above a visibility threshold (channel delta over 24) as reuse mismatches. Count a part as shared only when one asset file serves every scene; per-scene copies are scene-specific.
5. Replay layered assembly, show originals in order, then randomize designated slots every 10 seconds. Test one cycle. Deliver page, assets, manifest, and proof. When hosting is requested, verify public access signed out.
