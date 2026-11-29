# Face-based regions + full-auto NovelAI base scenes

Operator (2026-11-29): "全做" — regions should follow the actual image (face detection,
person segmentation rejected after 0/12 vs 12/12 test), and the full-auto mode (pick
characters in the scene page → NovelAI base → automatic repaint) agreed earlier.

- `ComfySceneBase.regions` faces|position; SSH face detection before each run, notes.
- `ComfyScene.novelai` + `/api/comfy/scene-autos` chains; scene page section + status list.
