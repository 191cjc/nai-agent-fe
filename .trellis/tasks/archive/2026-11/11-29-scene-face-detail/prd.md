# Scene face detailer toggle

Operator approved (2026-11-29) after the 11-28 face-detail comparison on the 4090:
multi-figure NovelAI-base repaints have blurry eyes; Impact DetailerForEach per figure
(face_yolov8m, each figure's own character LoRA and prompt) fixed it.

- `ComfyScene.face_detail {enabled, denoise, steps, threshold}`, default off; web turns it
  on when a NovelAI base is applied. Works for skeleton scenes too.
- Faces sorted by left edge pair with figures sorted by region centre.
- Custom-image provisioning adds ComfyUI-Impact-Subpack and `ultralytics/bbox/face_yolov8m.pt`;
  requirement check validates the detector model.
- Deploy afterwards (operator: "改好然后部署").
