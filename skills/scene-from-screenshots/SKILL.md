---
name: scene-from-screenshots
description: Use when rebuilding one or more screenshots as fixed-resolution HTML scenes with reusable graphical assets, browser pixel-diff proof, animated layers, and randomized combinations.
---

## Inspect and plan

1. Inspect every reference at native resolution. Inventory its dimensions, scene values, and supplied resources. Open layered art and inspect layer visibility, masks, and fonts. Record any design-note overrides.
2. Inspect every screenshot for padding, cropping, uneven margins, canvas height, frame offset, and scale bias. Choose one shared coordinate frame. Match separated landmarks on invariant UI, such as frame corners or tile edges.
3. Before carving, register every screenshot to that frame. Record the native canvas, visible crop, landmarks, and transform for each input: `frame_xy = scale * screenshot_xy + (dx, dy)`, measured from the top left. Check the overlay at landmarks across the frame. Resolve misalignment or document registration uncertainty before extracting affected parts.
4. Map each part to its source, registered bounds, paint order, and scene IDs. Use supplied layers, transparent characters, backgrounds, UI images, and fonts first. For each missing shared asset (frame, ribbon, title, tile, button), carve one master from the clearest registered source. Use other views to recover missing pixels in that master. Reference the same asset in every applicable scene.
5. Keep a separate record for each scene's backdrop, character, text, numbers, and ratings. Record expected asset sources and values directly from that scene's inputs before wiring up the page.
6. Use PNG or lossless WebP for exact pixels and alpha. Use lossy encoding only where precision is explicitly unimportant. Pack small components loaded together into a sprite sheet when it reduces requests without inflating the initial download.
7. For screenshot-derived assets, record unrecoverable regions, including occluded art and edges with ambiguous alpha. Name the combinations that expose each gap and cannot be verified as pixel-perfect.

## Build the reference scenes

1. Create a fixed-size stage at each reference's native dimensions. Place layers in shared coordinates. Apply the scene’s inverse registration transform and original viewport crop to reproduce its native framing and padding. Apply explicit overrides such as a pitch-black background (`#000000`).
2. Separate the background, frame, character containers, transparent characters, score plates, text, and rating icons. Match overlap and clipping to the reference. Inspect each character alone over contrasting colors for baked-in scenery or edge halos.
3. Build reusable score and star-rating components driven by values. Load real fonts and match weight, baseline, spacing, and line height. Keep text editable. Bind each reference's data to the same component tree.
4. Expose a deterministic selector for each reference with all layers settled and timers paused. Render every visible part from the component assets. Keep full reference images solely as comparison inputs.

## Prove the match

For each deterministic reference, assert that the rendered backdrop and character resolve to the sources recorded for that scene and that displayed text, numbers, and ratings equal its recorded values. Fail on any substitution, even if another scene looks similar. Check these bindings before applying visual exception masks.

1. Capture each selected scene in a real browser at native dimensions, 100% zoom, and device scale factor 1. Wait for image decoding and font loading. Save a lossless capture of the stage.
2. Compare equal-size decoded pixels in the same color space at zero tolerance, including antialiased edges. Save a visible diff PNG per reference and count changed pixels. For an explicit override, retain the full diff, show the exact exception mask, verify the replacement pixels, and report the count outside the mask.
3. Fix mismatches and recapture. Claim an exact match only for a zero count in the stated comparison area. Report unresolved differences and link each reference, capture, and diff. Limit fidelity claims to combinations with reference evidence.

## Animate and deliver

1. After verifying the static scenes, add a replayable assembly that reveals the background, frame, containers, characters, and score plates with their labels and stars in sequence. Preserve the verified final positions and stacking order.
2. Show each original scene in input order before randomizing. Use the requested interval (10 seconds by default). Randomize only designated data and assets. Reuse shared UI and fonts, and honor fixed background overrides.
3. Exercise the sequence through its first random change. Replay the assembly and repeat the reference diffs on its settled frames. Deliver the page, reusable graphics and fonts, asset plan, diff evidence, and recovery limits.
4. When hosting is requested, deploy the page and its assets to a public URL. Open it signed out and verify the scenes, fonts, graphics, and proof links load before sharing it.
