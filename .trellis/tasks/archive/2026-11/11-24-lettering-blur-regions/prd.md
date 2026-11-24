# Local blur and mosaic regions in the lettering editor

## Goal
In the comic lettering editor, let the operator blur or mosaic (pixelate)
parts of the image, e.g. soften a background or censor a detail, and export
the result together with the lettering.

## Requirements
- Toolbar buttons 「+ 模糊」 and 「+ 马赛克」 add a region (rectangle or ellipse).
- Region: drag to move, drag any of four corner handles to resize.
- Panel: effect (blur / mosaic), shape (rect / ellipse), strength (blur radius
  or mosaic cell size, image px), feather (soft edge, image px), duplicate,
  bring to front (among regions), delete.
- Effects sample the original image, are drawn under all balloons/text, and
  are identical in preview and export (original resolution PNG).
- Regions are saved with the layout in localStorage; old layouts without
  regions still load. Stored data is normalised/clamped.
- Browsers without canvas `filter` support fall back to a downscale blur.

## Acceptance criteria
- [x] Blur and mosaic regions can be added, moved, resized, edited, deleted.
- [x] Feathered and hard edges both work; ellipse and rectangle both work.
- [x] Export includes the effects; balloons stay sharp on top.
- [x] Reopening restores regions; layouts saved before this change still load.
- [x] lint / test / build pass; region geometry and normalisation unit tested.
