# Comic lettering editor for ComfyUI gallery images

## Goal
Let the operator letter a finished ComfyUI image like a manga page: speech
balloons, thought balloons, shout balloons, caption boxes and sound effects
(SFX), then download the lettered PNG. Diffusion models cannot render correct
(especially Chinese) text, so lettering is applied after generation.

## Requirements
- Entry: a 「镶字」 button in the ComfyUI gallery image viewer opens a
  full-screen lettering editor for that image.
- Elements: speech (ellipse), thought (cloud), shout (spiky), caption box
  (rectangle) and SFX (stroked text, no balloon).
- Per element: text (multi-line, Enter = line break), font size, font family
  (sans / serif), horizontal or vertical (top-to-bottom, right-to-left columns)
  writing, auto wrap after N characters; balloons have an optional tail whose
  tip can be dragged; SFX has rotation, fill and outline colours.
- Balloon size follows the text automatically.
- Direct manipulation on the image: click to select, drag to move, drag the
  tail handle; delete / duplicate the selected element; layer order follows
  creation (selected element can be brought to front).
- WYSIWYG: the preview and the export use the same renderer; export is at the
  original image resolution as PNG.
- Layout is remembered in the browser per image (localStorage, bounded) so
  reopening the editor restores the work. Nothing is sent to the server.
- The original image is never modified.

## Out of scope (later)
- Multi-panel page composition, server-side storage of layouts, custom font
  upload, balloon free-resize handles.

## Acceptance criteria
- [x] Gallery viewer shows 「镶字」; editor opens with the image.
- [x] All five element kinds can be added, edited, moved, deleted.
- [x] Vertical and horizontal Chinese text render correctly, including
      vertical punctuation (rotated ー…—～ and brackets).
- [x] Tail tip draggable for speech/thought/shout.
- [x] Export downloads a PNG at original resolution that matches the preview.
- [x] Reopening the same image restores the layout.
- [x] `npm run lint`, `npm test`, `npm run build` pass; pure layout/geometry
      code has unit tests.
