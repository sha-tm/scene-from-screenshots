---
name: scene-from-screenshots
description: Rebuild screenshots as swappable components with browser pixel-diff proof.
---

## Register and measure

1. Inventory screenshots, resources, fonts, and overrides. Record each scene’s assets and values. Choose a panel crop or surrounding screen. Before carving, align fixed landmarks across inputs. Record native dimensions, padding, crop, and screenshot-to-frame dx/dy/scale.
2. Render each scene as a flattened rebuild before splitting. Measure its diff against the original reference. Retain the best comparable flattened result as baseline. Fix crop, color space, override mask, and browser settings across comparisons. Pause timers, load fonts and images, and capture at native resolution, 100% zoom, DPR 1.

## Build replaceable parts

1. Use supplied resources first. Carve missing shared assets once. Isolate characters and props on transparency. Check cutouts on light and dark fills. Recover exposed backdrop pixels from matching views. Record occlusions, uncertain edges, and affected combinations.
2. Bind every appearance of a character or prop, including nested copies, to one asset ID. Store scale, position, and clip per instance. Toggle instances independently. Swap artwork through the shared binding.
3. Define each repeated component once. Bind icon, value, editable label, and state slots per instance. Select variants by state. Expose toggles and swaps for backdrops, instances, and text.
4. Render in paint order using fixed-size HTML, CSS, JavaScript, and matching fonts. Keep glow and shadow with their owner. Nine-slice stretchable frames and ribbons. Use lossless WebP or PNG for exact layers, lossy assets where permitted, and sprites when they reduce requests.
5. Write one compact `manifest.json` with component groups, slots, variants, asset paths, scene bindings, registration, and slice insets.

## Verify and deliver

1. Assert original bindings. After each split, diff the settled scene against its reference at zero tolerance. Report baseline/current changed pixels, percentages of compared area, and signed delta per scene and part using identical visible regions. Mark blended overlaps as composite.
2. If a split increases local or scene mismatches, recover that part’s source pixels, cut along its true alpha edge, and retest. Require each part and scene to match or beat baseline. Link reference, capture, diff PNG, and override mask. Reserve pixel-perfect claims for zero mismatches.
3. Exchange backdrops, shared artwork, and one repeated instance separately. Verify every scaled copy updates, edges stay clean, and unrelated slots retain their data. For one scene, use available alternates and identify untested swaps. Restore originals and repeat diffs.
4. Replay layered assembly, show originals in order, then randomize designated slots every 10 seconds or as requested. Test one cycle. Deliver page, assets, manifest, and proof. When hosting is requested, verify public access signed out.
