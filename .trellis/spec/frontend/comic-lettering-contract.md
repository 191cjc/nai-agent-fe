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

## Storage
- localStorage only: `comic-lettering:<imageId>` plus `comic-lettering-index`.
  Newest 40 layouts kept; empty layouts are removed. Stored JSON is untrusted:
  `normalizeLettering` drops unknown kinds and clamps sizes/wrap/text/item count.
- Lettering text is the operator's own data in their browser; it is never sent
  to the server or logged.

## Verification
Browser checks must use a synthetic image (canvas-generated), never real
gallery output; see the database/training-set privacy rule in AGENTS.md.
