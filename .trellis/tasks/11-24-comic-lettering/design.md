# Design

Pure front-end; no API or DB change.

## Files
- `apps/web/src/lettering.ts` — model types, defaults, normalisation of stored
  JSON, text layout (horizontal/vertical, wrap, punctuation), balloon geometry
  (ellipse / cloud / spiky / rect + tail), hit testing, and `renderLettering
  (ctx, layout, image?)` drawing onto any `CanvasRenderingContext2D`. Text
  measurement goes through an injected `measure(text, font)` so layout is unit
  testable in Node.
- `apps/web/src/lettering.test.ts` — node:test for layout, geometry, hit test,
  normalisation and storage pruning.
- `apps/web/src/LetteringEditor.tsx` — full-screen overlay: toolbar (add kinds,
  export, close), canvas preview (pointer drag in image coordinates via
  display scale), side panel editing the selected element.
- `ComfyWorkspace.tsx` ImageViewer: 「镶字」 button → `LetteringEditor`.

## Model
`Lettering { version: 1; items: LetterItem[] }`,
`LetterItem { id, kind: 'speech'|'thought'|'shout'|'caption'|'sfx', x, y,
text, size, font: 'sans'|'serif', vertical, wrap, tail: {x,y}|null,
rotation, fill, stroke }`. Coordinates are original-image pixels (center of
item; tail tip absolute). Stored under `comic-lettering:<imageId>` plus an
index key holding `{id, at}`; keep newest 40, prune others. Malformed stored
data is ignored (normalised with clamps).

## Rendering
Text block measured → content box; balloon box = content + padding (ellipse
scaled by √2). Tail = triangle from two base points on the balloon edge to the
tip, drawn before the outline fill so the joint is seamless (fill tail+body,
then stroke union via draw order: stroke tail, stroke body, fill body, fill
tail over seam). Thought tail = three shrinking circles. SFX: thick outline
(`lineJoin=round`) then fill, rotated around center.

Image source: the editor fetches the original via `store.imageUrl` then
decodes to an `HTMLImageElement`; once decoded, cache eviction revoking the
object URL does not affect drawing. Same-origin blob → canvas not tainted.

## Fonts
System CJK stacks (`Noto Sans CJK SC`, `Source Han Sans SC`, `PingFang SC`,
`Microsoft YaHei`, sans-serif / Noto Serif CJK SC, Songti SC, SimSun, serif).
Wait for `document.fonts.ready` before first render.
