---
name: scene-from-screenshots
description: Turn screenshots into a reusable web resource kit and an interactive review demo; supports screenshot-only webpage and game UI reconstruction.
---

Deliver the kit and a working demo, not just resemblance. Screenshots suffice; don't inspect the source page, DOM, or CSS in screenshot-only mode. Use extra files only if supplied for this build.

1. Read [runtime.md](references/runtime.md); install and run doctor if needed. Use the shipped tools. Author one scene spec: lock native references, separate paint-order layers, keep text live, bundle licensed fonts. Define shared components and slots once. Prefer responsive web layout and fixed stages for scene art. Never flatten the reference into the kit; label inferred art.
2. Run `KIT trial SPEC SESSION`. Read its decision and native hotspot boxes; compare those crops and isolate suspect cutouts on black/white. Inspect shared swaps and labels. Fix the biggest issue first and rerun in the same session, without asking the requester to steer. Only keep comparable non-regressions. Stop if exact, if two attempts in a row don't improve, or at four total. Don't chase a lower score by hiding layer defects or baking UI into the backdrop.
3. Open the retained offline preview and check the risky layers, a swap and a label edit. Hand over the retained assembly, assets, fonts, manifest, proof and preview. State remaining defects and which widths were tested. Only zero changed pixels is pixel-perfect. Keep references private unless authorized.
