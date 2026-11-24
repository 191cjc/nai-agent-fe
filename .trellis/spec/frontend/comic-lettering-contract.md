# Comic Lettering Contract

Manga-style lettering over a finished ComfyUI gallery image. Front-end only:
no API, database or ComfyUI workflow change.

## Entry and files
- `ComfyWorkspace.tsx` `ImageViewer` shows 「镶字」 once the original's object
  URL is loaded; it swaps the viewer for `LetteringEditor` (same fixed overlay
  layer, Escape returns to the viewer).
- `lettering.ts`: model, normalisation, layout, geometry, hit test, renderer,
  storage. `LetteringEditor.tsx`: UI only. Tests: `lettering.test.ts`.

## Invariants
- Coordinates are original-image pixels; the preview canvas has the image's
  natural size and is scaled by CSS. Pointer → image mapping uses
  `canvas.width / rect.width`.
- One renderer (`renderLettering`) for preview and export (WYSIWYG). Editor-only
  marks (selection box, tail handle) are drawn only when `selectedId` is passed;
  export never passes it.
- Export draws the decoded original then the lettering on a natural-size
  canvas and downloads PNG `<viewer file base>-lettered.png`. The source is a
  same-origin blob URL, so the canvas is never tainted. The original image on
  the server is never modified.
- The editor decodes the URL into its own `HTMLImageElement` once; later
  eviction/revocation in the ComfyStore object-URL cache does not affect it.
- Layout and geometry stay pure: text width comes from an injected `Measure`
  so Node tests can use a fixed-advance fake.
- Speech/shout tails are triangles; only `thought` draws bubble tails. Tail
  tips inside the body are not drawn. Shout spikes are seeded by item id so they
  do not jitter between renders.
- Vertical writing: columns right-to-left, glyphs top-to-bottom, long marks
  and brackets rotated 90°, 、。，． shifted to the upper right.

## Blur / mosaic regions
- `lettering-regions.ts` (tests: `lettering-regions.test.ts`). Regions are
  rect or ellipse, centre + size in image px, with `strength` (blur radius or
  mosaic cell px) and `feather` (soft edge px).
- Draw order is fixed: original image → regions (each sampling the original,
  not earlier regions) → lettering → editor-only selection marks. Regions are
  never drawn above text; hit testing checks lettering before regions, and the
  selected region's corner handles before anything.
- Mosaic cells align to a global `strength` grid so moving a region does not
  shimmer. Blur samples a margin of `3 × strength` around the region and draws
  a sharp copy underneath so image borders do not fade to transparent.
- Without canvas `filter` support, blur falls back to downscale/upscale and
  edges are hard; keep that fallback.
- The preview passes a `RegionCache` (keyed by region geometry/settings, pruned
  to the regions of the current frame) so dragging balloons does not re-blur.
  Export renders without a cache.

## Storage
- localStorage only: `comic-lettering:<imageId>` plus `comic-lettering-index`.
  Newest 40 layouts kept; layouts with no items and no regions are removed.
  `regions` is optional in stored JSON (layouts saved before regions load with
  none); item and region ids share one namespace and are de-duplicated. Stored JSON is untrusted:
  `normalizeLettering` drops unknown kinds and clamps sizes/wrap/text/item count.
- Lettering text is the operator's own data in their browser; it is never sent
  to the server or logged.

## Verification
Browser checks must use a synthetic image (canvas-generated), never real
gallery output; see the database/training-set privacy rule in AGENTS.md.
