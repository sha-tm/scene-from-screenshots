---
name: scene-destruct
description: Use to produce an illustrated layer breakdown from one or more screenshots and optional art, UI assets, fonts, or design notes. Show actual paint order, shared components, and scene-specific content.
---

1. Run [scene-from-screenshots](../scene-from-screenshots/SKILL.md) first on all supplied inputs. Use its layered page, asset map, and reference checks. Carry forward any unresolved differences.
2. Select each original scene with animation and randomization paused. Inspect the settled page. At each overlap, hide and restore one component at a time to see what it covers or reveals. Trace clipping, masks, pseudo-elements, and nested stacking contexts. Use observed foreground and background relationships as evidence. CSS z-index alone cannot establish paint order.
3. Group components by that observed order, back to front. Mark non-overlapping siblings as peers when their relative order is unobservable. Split a component into back and front parts if another layer passes between them.
4. Render each layer alone on a transparency grid at its original stage position. Preserve its masks and crop. Label each panel with the layer name and order. Reassemble the layers and diff the result against the settled page to check for missing pixels or changed overlaps.
5. Deliver a visual stack for each scene. Show shared masters once in a common gallery and link their panels to every scene that uses them. Label scene-specific panels with their owner. Separate reusable UI shells from scene-specific values. With one scene, show the full stack and mark reusable components as reusable within that scene. Reserve cross-scene labels for observed sharing.
