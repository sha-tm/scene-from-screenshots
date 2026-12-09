---
name: scene-destruct
description: Show isolated layers in observed paint order and identify reusable and scene-specific components.
---
1. Run [scene-from-screenshots](../scene-from-screenshots/SKILL.md) on all screenshots and optional resources. Use its settled scenes, manifest, swap results, and proof limits.
2. Toggle layers at each overlap to establish actual paint order. Inspect masks, clipping, pseudo-elements, and stacking contexts. Mark unordered peers and split components whose parts interleave.
3. Reuse the page’s toggles to show each backdrop, character or prop, component instance, and text field alone on a transparency grid. Preserve position and crop. Label its group, component, slot or variant, and place in the stack. Reassemble, diff against the settled scene, and show each part’s baseline-to-current pixel delta against the reference.
4. Show each shared asset or component definition once. Link every instance, including scaled copies in nested slots, to its definition. Label scene-specific layers and values by owner. For one scene, show its full stack and identify reusable components.
