---
name: scene-from-screenshots
description: Use when rebuilding one or more screenshots as fixed-resolution HTML scenes with reusable graphical assets, browser pixel-diff proof, animated layers, and randomized combinations.
---

## Inspect and plan

1. Inspect every reference at native resolution. Inventory its dimensions, scene values, and supplied resources. Open layered art and inspect layer visibility, masks, and fonts. Record any design-note overrides.
2. Before extracting anything, map each visible part to its source, bounds, stacking order, and reuse across scenes. Distinguish shared components from scene-specific art and variable data.
3. Use supplied layers, transparent characters, backgrounds, UI images, and font files first. Export each shared asset once. Choose PNG or lossless WebP for exact pixels and alpha. Use lossy encoding only where precision is explicitly unimportant. Pack small components loaded together into a sprite sheet when it reduces requests without inflating the initial download.
4. Carve from screenshots only for missing assets. Compare all references for unobstructed pixels. Record each unrecoverable region, including occluded art and edges with ambiguous alpha. Name the character, background, or rating combinations that expose each gap and cannot be verified as pixel-perfect.

## Build the reference scenes

1. Create a fixed-size stage at each reference's native dimensions. Position assets at measured pixel coordinates. Apply explicit overrides such as a pitch-black background (`#000000`).
2. Separate the background, frame, character containers, transparent characters, score plates, text, and rating icons. Match overlap and clipping to the reference. Inspect each character alone over contrasting colors for baked-in scenery or edge halos.
3. Build reusable score and star-rating components driven by values. Load real fonts and match weight, baseline, spacing, and line height. Keep text editable. Bind each reference's data to the same component tree.
4. Expose a deterministic selector for each reference with all layers settled and timers paused. Render every visible part from the component assets. Keep full reference images solely as comparison inputs.

## Prove the match

1. Capture each selected scene in a real browser at native dimensions, 100% zoom, and device scale factor 1. Wait for image decoding and font loading. Save a lossless capture of the stage.
2. Compare equal-size decoded pixels in the same color space at zero tolerance, including antialiased edges. Save a visible diff PNG per reference and count changed pixels. For an explicit override, retain the full diff, show the exact exception mask, verify the replacement pixels, and report the count outside the mask.
3. Fix mismatches and recapture. Claim an exact match only for a zero count in the stated comparison area. Report unresolved differences and link each reference, capture, and diff. Limit fidelity claims to combinations with reference evidence.

## Animate and deliver

1. After verifying the static scenes, add a replayable assembly that reveals the background, frame, containers, characters, and score plates with their labels and stars in sequence. Preserve the verified final positions and stacking order.
2. Show each original scene in input order before randomizing. Use the requested interval (10 seconds by default). Randomize only designated data and assets. Reuse shared UI and fonts, and honor fixed background overrides.
3. Exercise the sequence through its first random change. Replay the assembly and repeat the reference diffs on its settled frames. Deliver the page, reusable graphics and fonts, asset plan, diff evidence, and recovery limits.
4. When hosting is requested, deploy the page and its assets to a public URL. Open it signed out and verify the scenes, fonts, graphics, and proof links load before sharing it.
