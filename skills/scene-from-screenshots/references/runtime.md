# Runtime input (version 1)

Use the installer and command prefix in the repo README. Installed as a
standalone skill, run `python3 scripts/install.py` from its folder. Build from
a project directory with a JSON spec, local screenshot references and any
derived art/fonts. No network or original web page is needed for a build.
Paths in the spec are relative to the spec file; they cannot escape that folder.

```json
{
  "version": 1,
  "title": "Weekly rewards",
  "assets": {
    "badge": {
      "role": "icon",
      "notes": "Visible edge only; unseen pixels are inferred.",
      "variants": {
        "gold": {"file":"desktop.png","crop":[52,33,40,40],"polygon":[[20,0],[40,20],[20,40],[0,20]]},
        "silver": {"file":"assets/silver.png"}
      }
    }
  },
  "fonts": {"label":{"file":"fonts/label.woff2","license":"fonts/OFL.txt","weight":600}},
  "css": "theme.css",
  "notes": ["The backdrop behind the panel is reconstructed."],
  "components": {
    "reward": {
      "slots": {"label":"Claim","badge":"gold"},
      "class": "reward",
      "nodes": [
        {"id":"badge","kind":"art","asset":"badge","variant":"$badge","alt":"","box":[8,8,40,40]},
        {"id":"label","kind":"text","text":"$label","font":"label","box":[56,12,120,32]}
      ]
    }
  },
  "scenes": [{
    "id":"home","title":"Home","size":[800,480],"reference":"desktop.png",
    "layout":"responsive","registration":{"dx":0,"dy":0,"scale":1,"crop":[0,0,800,480]},
    "views":[{"id":"mobile","size":[390,640],"file":"mobile.png"}],
    "nodes":[{"id":"reward","role":"ui","component":"reward","slots":{"label":"Claim reward"}}]
  }]
}
```

- Assets are PNG/JPEG/WebP; output is lossless PNG with source alpha preserved.
  Crop boxes are integer `[x,y,width,height]`; optional polygons use crop-local
  coordinates and produce antialiased alpha. Pre-author tricky mattes or hidden
  fills as images; crop+polygon does not remove all background color from edges.
  Don't use a reference copy or tiles that collectively flatten the scene.
- Nodes paint in listed order; nested nodes paint within their group. IDs are
  lowercase kebab case with unique siblings. Fixed boxes use local CSS pixels;
  omit boxes for responsive flow and use `class` plus optional local `theme.css`.
  That file travels unchanged, so use solid fills or gradients there and bind
  image resources via nodes. Non-native widths without references are layout
  checks, not similarity results. Use `layout:"fixed"` for real fixed stages.
- Kinds: `group` (default), `art`, `slice`, `text`, `button`. Groups and slices
  can contain children. Nodes may specify `fill` (six-digit hex), `clip`,
  and a semantic `role`. Mark a UI-only group `role:"ui"` to hide it and its
  descendants in UI-off mode. A button is semantic HTML, not invented product logic.
- Slices use native CSS border-image with `insets:[top,right,bottom,left]` and
  optional `fill_center:true`. A 3-slice horizontal bar uses zero top/bottom
  insets; use 9-slice when both axes need protected borders and corners.
- Components bind one reusable definition to per-instance `slots`; a value
  beginning with `$` refers to a slot. Slots can supply text, asset IDs or
  variant IDs, including nested component bindings. Keep the same asset ID
  on every shared appearance. Use role and notes to distinguish art that is
  reused, reconstructed, or intentionally local. Registration metadata is
  recorded; place layers in reference pixels or align them before authoring.
- Font IDs declare WOFF/WOFF2 plus a license and exact weight. Local WOFF files
  are exported separately. Chromium checks declared face loading and actual
  glyph fallback for the rendered text, not every possible future edit.
- The demo displays the live assembly separately from proof snapshots.
  `proof.json` records Chromium version, DPR1, RGB MAE, exact changed pixels
  and percent, and the count with any channel delta above 24. A baseline
  rejects changed reference pixels, capture settings or worsened measurements
  per matched view. It is not a substitute for checking cutout quality,
  reusability or whether a resize still looks right.

## Self-review

1. On a clean install run `doctor`, then build to a fresh folder.
2. Open the demo. Test desktop and 390px. Isolate cutouts on black/white,
   toggle UI, replay in paint order, edit live text, and swap a shared asset.
   Check its small/scaled/nested copies and unrelated labels; reset.
3. Compare original, rebuild, and diff. Iterate with `--baseline` against
   locked captures. Describe any reference-vs-clean-art tradeoff explicitly.
4. Open the delivered demo from the actual output location and verify asset
   downloads. Share it with the requester alongside the files, not a metrics
   report alone.

Repo regression test: run `python tests/smoke.py --browser /path/to/chromium`
from the repo using the installed Python, or omit `--browser` with the
installer's pinned browser. Generates a synthetic fixture unless `--keep DIR`
is passed to retain the sample kit for inspection.

Use sRGB reference exports for meaningful RGB comparisons. The baseline also
locks OS and CPU architecture; use the same installed system fonts when the
scene relies on one. Prefer bundled fonts for measurement.

## Bounded geometry and review loop

Use `KIT trial SPEC NEW_SESSION --auto-fit` for one unattended alignment run.
It records the initial verified demo and then makes up to three mechanical
passes. It stops at exact, no safe improvement, rejection, or the budget.
`trial.json` identifies the retained portable kit, offline preview, and
`automatic_fit.accepted_spec` beside the input. Fitted specs are written only
as separate files; unrelated project files and the original stay unchanged.
Use the steps below when iterating an authored candidate or investigating one
specific component.

1. Run `KIT trial SPEC SESSION` to record a reproducible baseline and open its
   offline demo at 390px. Every scene in a trial needs a native screenshot.
2. Run `KIT fit SPEC NEW_SPEC` to search authored fixed-position UI/art/text
   automatically. It tries up to 12 high-error layers per eligible scene,
   at most four scenes per invocation, and at most 12 Chromium-tested
   translations per layer. Auto fitting skips scenery and responsive scenes.
   Use `--scene ID` to narrow search, or add `--layer parent/child` for a known
   fixed layer. Defaults are 8 CSS px automatic and 40 px explicit (maximum 48).
   Moves must improve native error without regressing any reference view.
   It verifies the hidden scene is pixel-identical before and after each
   accepted move, protecting unrelated pixels even with overlap or clipping.
3. On `improved`, run `KIT trial NEW_SPEC SESSION` against that same baseline.
   On `unchanged`, keep the accepted spec. Read `SESSION/trial.json` and
   stop on an exact match, two non-improvements, or four total trial attempts.
   A rejected or tied candidate never displaces the accepted kit.
4. Open the accepted review. Positional accuracy does not grade matte quality,
   reconstruct hidden artwork, or prove that component boundaries are useful.

The input spec is never edited. Choose a new output file beside it so asset
paths stay relative. Translation fitting does not change size, restyle text,
or modify responsive layout.

## Shared fixed-component fitting

Use `KIT trial SPEC NEW_SESSION --shared-fit` when you can identify a repeated
fixed component from screenshots. Keep the existing spec boxes as the baseline;
this feature searches deltas, not an absolute common size. Add a top-level
`fit_groups` array:

```json
[
  {
    "id": "reward-grid",
    "shared": ["width", "height", "gap_x", "gap_y", "inset_x", "inset_y"],
    "instances": [
      {"scene":"garden","layer":"rewards/tile-a","column":0,"row":0,"inset":"label"},
      {"scene":"garden","layer":"rewards/tile-b","column":1,"row":0,"inset":"label"},
      {"scene":"temple","layer":"rewards/tile-a","column":0,"row":0,"inset":"label"}
    ]
  }
]
```

- Choose only needed dimensions. Every member is a directly authored,
  explicitly boxed layer or component instance in a reference-backed fixed
  scene. Grid indices start at zero and default to zero. A gap delta moves by
  `column × gap_x` / `row × gap_y`; each scene also has its own x/y anchor.
- Width and height resize the outer box using its existing CSS or slices.
  They do not rescale/repaint art or automatically change fixed child boxes.
  For inset axes, `inset` is a relative path to an explicitly boxed authored
  descendant or child in a component definition. Include every instance that
  uses an edited definition; undeclared changes fail the rebuild check.
- Each parameter/anchor coordinate is bounded to ±4 CSS pixels. Up to three
  groups, 24 members and eight reference-backed captures per group. Masked
  crop matching ranks up to 360 shared proposals; Chromium checks up to 28
  shortlisted vectors per group. The shortlist is heuristic, not exhaustive.
- A candidate must improve total RGB error without increasing MAE or exact
  changed-pixel count in any view. Hiding the declared roots before/after
  must leave identical pixels; final rebuilt frames must match the verified
  frames. All undeclared boxes/content must stay unchanged.
- See `SESSION/trial.json` for `shared_fit` (baseline/final metrics, accepted
  spec and per-group decisions) and `accepted` (verified offline demo/kit).
  No safe gain is a legitimate result: the baseline is retained. The demo
  opens both views at 390px (fixed scenes scale, not reflow).

## Graphics near live text

If a text or inset pass stalls, ask whether the screenshot shows a separate
graphic rather than another character. Run `KIT trial SPEC NEW_SESSION
--graphic-fit` on the accepted draft. The fitter looks near live labels in
fixed reference views, isolates compact, bounded foreground evidence and
infers transparent edges against a clear local backdrop. Nearby words stay
live and buttons keep their names and click targets. The same logical slot
shares one asset ID across scenes; repeat crops deduplicate and differences
stay as variants. It does not need the original page, its fonts, or its code.

For ambiguity, an optional top-level `graphic_hints` entry can specify
`scene`, `layer`, `side`, a small native `region: [x,y,w,h]`, and an `asset`
name. An added `placeholder` must be a single symbol separated from live
words. Optional `text` must agree with the words that stay live. A standalone
noninteractive symbol takes an informative `alt`; paired decorative art has
empty alt. A hint narrows the search, not its evidence or regression checks.

The trial records native reference metrics, accepted separate PNGs and any
unresolved candidates. Reject rectangular backdrop copies, clipped or dirty
edges, and any change to unrelated pixels. Chromium must show no regression
in any reference view and the offline review must open. A no-op is expected
where true text, touching ink, shadow, texture or an unclear backdrop makes
a reusable matte unreliable. The pass does not classify all possible text
and art or infer invisible pixels.

## Live typography fitting

`KIT trial SPEC NEW_SESSION --type-fit` fixes text mechanically before
considering graphic extraction. Use only fonts included in the spec’s
`fonts` map with their licenses. Each font ID names a real physical face
with an authored numeric weight; include alternate weights as separate IDs.
The fitter does not download fonts, infer an exact proprietary font from a
screenshot, or accept synthetic bold or missing-glyph fallback.

Declare `type_groups` alongside the scenes:

```json
[
  {
    "id": "headlines",
    "instances": [{"scene":"desktop","layer":"headline"},{"scene":"mobile","layer":"headline"}],
    "fonts": ["copy-regular","copy-semibold","copy-bold"],
    "alignments": ["left","center"]
  }
]
```

Members are authored live text or buttons in fixed reference views. Typeface
and offsets are shared per group; size/leading, `letter-spacing` (tracking) and
`word-spacing` changes start from each member’s own browser-computed CSS
pixels, including fractional input. The fitter keeps these separate. Group
only blocks intended to share corrections. Too-short strings are
inconclusive for tracking, and labels without interword spaces skip word
spacing. Use `allow_wrap: true` only if different break positions are
acceptable, without clipping.
Words, semantics, outer boxes and unrelated paint stay locked. A browser
font coverage check rejects any face rendered using fallback glyphs.

A bounded search tests face, size and fractional spacing in clipped Chromium
paint templates. When the signal is clear, the first visible glyph anchors a
comparison with the second and later glyphs; after within-word drift, a
separate next-word residual can suggest word spacing. Those are proposals,
not independent glyph transforms or evidence that a font file was identified.
The fallback searches the full text even if glyph matching is inconclusive.
Reused font-coverage checks and small placement templates keep the search
bounded; finalists are scored again in every full Chromium view. An early
incumbent in `trial.json` is browser-verified, not yet the accepted offline
kit. On confidently flat backgrounds, measured stroke
coverage must not worsen, even if a thinner render lowers RGB error. When
source ink cannot be isolated, weight is marked unverified rather than
claimed as a match. The accepted spec and offline demo must independently
reproduce the approved pixels without regression. Read `type_fit` in
`trial.json` for face/weight, attempts, full-view MAE, and before/after scores
inside the changed typography footprint. A no-op is a valid result, not a
claim that no better font exists. With both `--type-fit --graphic-fit`, the
graphics stage starts from the verified best typography spec.

### Accuracy polish: solid ink and phase

On a verified matching flat backdrop, repeated solid native ink pixels from
independent positions may propose a plain live CSS text color. Mixed ink,
overlays, clipping, a different backdrop or insufficient core pixels make
it uncertain and leave color alone. This pass never alters the backdrop,
copies a reference patch or claims to recover a proprietary source font.
Nearby fractional placement phases may be rescored with the same full-view
proof. A candidate may produce exactly the same pixels at more than one
phase; the result proves the tested pixels rather than unique source CSS.
One-level channel differences still count as changed pixels.

### Optional portable font lookup

`kit.py fonts "Google Sans" --text "Editable title"` lists exact physical
host faces and independently pinned redistributable candidates. `fonts auto`
resolves the fixed 20 downloaded-font names in prevalence order; the first-choice body/platform probes remain a separate baseline list. Host aliases and substitutes are
not exact faces; system-only candidates are not copied into a kit. The two
October 2026 popularity lists in `font-registry.json` distinguish 556
first-choice body values from 566 homepages' downloaded-font observations.
The separate mock ranks use neutral shaped glyph contours, advances and
vertical metrics, not captures or source files from the site being recreated.
A close mock remains an approximation, even if a particular label matches.

To prepare a former cache miss explicitly, run `kit.py fonts FAMILY --install
--cache DIR`. Normal lookup and rendering do not fetch fonts. Preparation
checks the installed face first. It otherwise verifies pins for official
source/notice bytes and the lossless prepared font. You can also prefill the
cache offline with the exact `ID.woff` or `ID.woff2` and `ID-license.txt`.
A system-only face does not make an offline kit portable. Unknown names,
unavailable versions, missing glyphs, or mismatched checksums never fall back
under the requested identity.

Add `"font_lookup":{"family":"Google Sans","weight":400,"width":5}` to
a type group (or `"family":"auto"`), preserve its authored candidate list,
and run `kit.py trial … --type-fit --font-cache DIR`. At most three new
eligible faces per group, within the six-face limit, are offered to existing
Chromium gates. A fresh build verifies the pinned identity as actually
rendered; configured valid variable axes are explicit. The report distinguishes
exact-family candidates from measured neighbors. This is opt-in candidate
selection, not a promise of an exact match.

### Discover missing decorative art

Use the same `kit.py trial INPUT OUT --graphic-fit` path. Label-adjacent
discovery still runs without hints. Away from labels, the runtime also scans
existing fixed `kind: "group", role: "decoration"` surfaces without any
per-icon hints. Open a coarse window for an unclassified decorative surface:

```json
{"residual_regions":[{"scene":"scene-main","id":"toolbar-art","box":[24,16,240,92],"purpose":"art"}]}
```

Describe intent and group larger surfaces; do not trace the desired icon.
The search finds separate residual components and ranks their rendered
RGB gain, reusing byte-identical transparent assets across scenes. It
rejects overlap with known live text, controls and foreground artwork,
aligned text-like marks, dubious edges and busy underlays. Unhinted
decoration groups require chromatic evidence; monochrome marks may need
explicit art intent. This isn't OCR or a guarantee about untranscribed
marks: leave uncertain text unresolved and put it back as live text.

An accepted attempt must improve its fixed native Chromium reference,
regress no view and change no unrelated pixels. The receipt gives the
asset ID/variant, native box, actual crop metrics and an inferred-alpha
sheet (reference, before, after, diff, black, white); use the offline
demo's Paint order, Matte, variant swap and text-edit controls to review.
A single screenshot cannot prove hidden background or uniquely determine
edge alpha. No rectangular source replay is added to the kit.

Byte-identical cutouts share an asset without a new render. A possible pair
across distinct quiet backgrounds can instead produce one joint matte: the
runtime checks aligned silhouettes and compatible opaque detail, then measures
Chromium's byte blending against the two known fills. At most one such pair
gets a fresh browser comparison after both standalone placements pass.
A pixel-identical replacement may be kept to remove the duplicate. Each shared placement must match
or beat its independently rendered matte in RGB error and changed pixels,
in addition to the full-frame gates. Otherwise the independent assets remain.
Near duplicates, ambiguous alignments and textured underlays are not collapsed.


## Setting and foreground ownership

For fixed screenshot scenes, inventory every removable family, including
foreground figures, frames, cards, controls and live labels. UI off is not
Setting only. Keep the setting as one art node and group each other family
under its own top-level owner. Complete fitting first, then set `separation`
on the final scene to audit its complete inventory:

```json
{"setting":"setting","inferred_mask":"separated/inferred-mask.png",
 "families":[{"id":"hero","owner":"hero","box":[32,15,160,230]},
             {"id":"chrome","owner":"chrome","box":[8,6,630,360]}]}
```

To generate candidates from screenshot pixels, create `plan.json` beside
the reference and run `KIT separate plan.json separated` into a new directory.
Choose coarse, native contour points around visibly removable regions.
Use `underfill` for authored UI/text and `cutout` for separable artwork:

```json
{"reference":"screen.png","regions":[
 {"id":"hero","mode":"cutout","points":[[12,52],[62,21],[114,86],[65,193],[17,150]]},
 {"id":"label","mode":"underfill","points":[[130,43],[204,43],[204,76],[130,76]]}
]}
```

For soft figures, add `"edge_px":4` (2–8 pixels) to a cutout. The coarse
contour protects the opaque core and defines the uncertain range.
Optional `"holes":[[[x,y],...],...]` mark original visible openings.
Use disjoint trimaps; low contrast or an opaque edge reaching the
outer rim causes abstention. Inspect the reported edge over the original.

The runner tests local fill, axis continuation, and a blend favoring
shorter opposite-edge gaps on a withheld strip of *visible* nearby pixels.
This tests seams, not hidden truth. Visible pixels outside the inferred
mask are unchanged. Fully enclose chrome or shadow edges; mark hollow
frames with narrow strips rather than covering the center. Keep exposed
setting unresolved if neither visible continuation nor an authorized
second view gives clean scenery.

In the demo, use **Setting only**, not UI off. Check moved/hidden owners,
panel-only views with their nested labels, and cutouts on black/white and
the source-edge overlay. Include each family's full painted footprint.
Insufficient outside rim makes edge quality uncertain. Native
ownership evidence is saved in the proof and demo. An unchanged footprint
fails ownership even when the combined scene matches exactly. A renderer
cannot judge every ghost or background halo; a draft needs independent visual
review before acceptance. `KIT archive kit review.zip --draft` explicitly
exports the unapproved screenshot kit.

## Handoff gate

Run this loop before handing off (not as a suggestion for the next turn):

1. **Freeze.** Keep original screenshots byte-identical. Record the runtime
   revision and Chromium version; save the first native proof. Do not compare
   different references, viewport sizes or engines.
2. **Inspect.** Examine actual native imagery, not just status flags. Setting
   only must show no foreground or recognizable ghosts. A panel-only view must
   show its authored shell and live labels, not its portrait or fragments.
   Hide or move the portrait and inspect its old footprint. Read the
   source-edge overlay and both neutral mattes at native scale; a missing rim,
   abrupt cut or halo is evidence against the cutout, not permission to hide it.
3. **Repair once, then decide.** Target a named setting, ownership or edge
   failure before cosmetic or score-only fixes. Repair that layer, not the whole scene:
   rebuild a baked panel shell with an independent CSS/slice primitive; narrow
   a coarse trimap or mark a supported hole; constrain an overbroad wipe to the
   occupied envelope. If visible donors do not bracket the gap on the same
   surface or fail to predict held visible patches, leave that setting
   region inferred and unresolved. Icon polishing is not a substitute. Compare with
   `KIT build fix.json new-kit --baseline first-kit/proof.json` and inspect the
   same isolated views again. Keep the repair only if it resolves the named
   visual failure, regresses no native view, and preserves unrelated paint.
   Read `ownership_comparison` for machine findings and their before/after
   proof images. A null result means no comparable capture, not a cleared
   check. Inspect visual-only defects against the corresponding images.
   Otherwise keep the prior bytes as draft or leave the failed layer
   unresolved; never present a rejected starter as ready.
4. **Record and deliver.** Save a short handoff with the actual commands used
   (including install, separation if used, baseline, repair/check and export),
   input/output paths and per-view before/after scores. For each failed check
   name the layer, evidence file, keep/revert/unresolved decision and blocker.
   Include the editable spec and the source inputs it needs, offline demo,
   proof, and any preparation plan/receipt. A control instead of a real
   screenshot and an inferred fill instead of true setting must be labeled.

Screenshot archives carry `scene-spec.json` as an authored spec snapshot;
keep its project inputs alongside it for reruns. If the setting comes from
`separate`, reference its emitted JSON as `separation.receipt`, e.g.
`"receipt":"separated/separation.json"`. The kit checks its recorded native
reference, mask and setting pixels against the chosen assets and includes
the receipt with the proof. This checks the recorded decoded pixel IDs and
opaque setting, not command execution, plan authenticity, visual approval
or cutout identity. If the setting was authored
instead, say so and do not claim the command ran.
