---
name: scene-destruct
description: Show isolated layers in observed paint order and identify reusable and scene-specific components.
---
1. Run [scene-from-screenshots](../scene-from-screenshots/SKILL.md) on all screenshots and optional resources. Use its settled scenes, manifest, swap results, and proof limits.
2. Establish paint order from pixels: where layers overlap, the layer in front keeps its pixels, and a pixel identical across scenes belongs to the layer in front there. Split components whose parts interleave and mark unordered peers.
3. Show each backdrop, character or prop, component instance, and text field alone on a transparency grid, keeping position and crop. Label its group, component, slot or variant, and stack position. Reassemble and diff against the settled scene.
4. Show each shared definition once. Link every instance and variant, including scaled copies in nested slots, to its definition. Label scene-specific layers, per-scene copies, and synthesized pixels by owner. For one scene, show its full stack and identify reusable components.
