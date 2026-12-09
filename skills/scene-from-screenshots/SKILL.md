---
name: scene-from-screenshots
description: Rebuild screenshots as fixed-resolution HTML scenes with reusable components, browser pixel diffs, and animated assembly.
---

## Register the inputs

1. Inventory all screenshots, layered art, transparent assets, fonts, and design notes. Record each scene’s expected backdrop, artwork, values, and overrides from its inputs.
2. Choose a panel crop or rebuild the dimmed surrounding screen for each input. Record the choice, reason, native canvas, and crop bounds.
3. Before carving, inspect padding, uneven margins, clipped edges, canvas height, offset, and scale. Align every input to one shared frame using separated UI landmarks. Record each top-left transform as `frame = scale × screenshot + (dx, dy)`. Verify landmark overlays.

## Define and build components

1. Build the tree around parts a user can replace. Give the backdrop, each character or prop, each repeated instance, and each text field an independent visibility toggle and binding. Keep placement and clipping on the receiving slot.
2. Define each repeated component once. Instantiate it at every matching position with its own icon, value, label, and state slots. Select variants by state. Bind each original scene to its own assets and values.
3. Use supplied resources first. Carve each missing shared asset once from registered views. Isolate each character or prop on transparency. Recover the exposed backdrop from matching source pixels. Record occlusions, uncertain edges, and combinations they leave unverified.
4. Inspect frames, plaques, and ribbons for fixed corners and repeatable or stretchable spans. Carve suitable art as a 9-slice master, record its insets, and verify corners and seams at each observed size.
5. Write one compact `manifest.json` listing components, parent/child groups, slots, variants, asset paths, and scene bindings. Record registration, crop, and source bounds alongside each scene or asset.
6. Build a fixed-resolution stage in plain HTML, CSS, and JavaScript. Apply inverse registration and the chosen crop. Render parts in observed paint order. Keep any reference glow or shadow within its owning component. Check alpha on light and dark fills. Render editable text with matching font metrics.
7. Minimize files and transfers. Use PNG or lossless WebP for exact layers, lossy assets only where precision is optional, and sprite sheets when they save requests at comparable weight.

## Verify and deliver

1. Select each original scene deterministically with timers paused. Fail if rendered asset sources or slot values differ from that scene’s input record. Wait for fonts and images. Capture the settled stage in a real browser at native size, 100% zoom, and device scale factor 1.
2. Diff against the matching reference crop in one color space at zero tolerance. Link reference, capture, and diff PNG. Report changed/compared pixels and their percentage. For requested overrides, show the full diff and exception mask, verify replacement pixels, and report the unmasked result.
3. Report the same counts and percentages per layer against supplied layer references where available. For flattened inputs, compare visible regions by layer, label blended overlaps as composite, and mark hidden regions unverified. Fix mismatches and recapture. Claim pixel-perfect only for verified areas with zero changed pixels.
4. In a browser, exchange the backdrop, a character or prop, and one repeated instance between two scenes, one binding at a time. Toggle each replacement off and on in both scenes. Check edges, exposed pixels, slot fit, and sibling bindings. Restore originals and repeat their diffs. For one scene, use compatible instances or supplied alternates and report untested swaps.
5. Add replayable back-to-front assembly. Show original scenes in order, then randomize designated slots at the requested interval (default 10 seconds). Test the first random change and repeat settled-frame diffs after replay.
6. Deliver the page, assets, manifest, diff evidence, and recovery limits. When hosting is requested, deploy publicly and verify the page, assets, and proof links signed out.
