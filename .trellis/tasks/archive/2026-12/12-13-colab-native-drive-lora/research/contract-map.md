# ComfyUI contract reading map

The full `.trellis/spec/backend/remote-comfyui-contract.md` exceeds the automatic injection limit. Read the relevant sections directly by heading before implementation and review. Anchors below are from the December 13 working tree.

- All children: `Signatures` (line 12), `Contracts` (65), `Validation & Error Matrix` (676), `Tests Required` (706), and `Wrong vs Correct` (720). Preserve owner/Origin isolation, private key handling, explicit host trust, concurrency guards, and offline tests with synthetic shell inputs and fake connectors.
- Readiness: `Colab acquisition from the GPU popover` (618) and `Colab bridge diagnostics` (650). Keep the single worker, explicit model, bounded retries, external-controller block, pinned port, no paid replay and allowlisted diagnostics. The current operator rules require SSH-only setup and native Drive verification before drawing.
- Native reader: `Anima v1.0 Pipeline & ComfyUI Studio UI` (506), `Contracts` (especially lines 81 and 88), `Good / Base / Bad Cases` (700). The older GPU-rclone/SFTP fallback examples apply only to other hosts after this change. Do not use their real GPU verification procedures during this task.
- Retention: `LoRA training` (428), the library interface at line 36 and Anima-specific behavior at line 506. Preserve owner-scoped manual imports, output name checks and character/style distinctions. The new recovery policy is for new managed runs only and never permits deleting files still used by a trainer or verifier.
