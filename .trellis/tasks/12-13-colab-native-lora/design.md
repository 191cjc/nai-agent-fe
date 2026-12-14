# Native mirror reader

## Target and selection

Use the prior child's shared server-side classification for the fixed, pinned Colab drawing target. Pass the resolved target associated with the actual SSH session through the provisioning and run-check paths; never choose a transport by a client flag, display name, GPU model, profile name or global rclone setting. A blocked Colab target is not eligible for legacy fallback. Leave generic hosts' existing configuration and transfer order alone.

Preserve `ConnectService._plan` deferral and Hugging Face base assets. Prevent explicit provisioning of a full LoRA list on the managed Colab startup path. For scene preflight and queued rendering, resolve only graph-selected names reported missing by `RunService._check_with_loras` against library metadata. Keep ordinary missing-model reporting for names outside the library. Do not enumerate the Drive library or copy siblings.

## Transfer and reporting

Under the existing per-SHA lock, recheck the GPU cache with `LORA_CHECK`. On a miss revalidate runtime ownership and the native mount, derive the source only from a validated 64-character lowercase SHA-256 and the fixed `MyDrive/nai-colab/loras` root. Refuse unsafe paths. Copy only this regular file into a bounded, isolated temporary file in the target directory, with a timeout and cleanup of this attempt's partial. Reuse the size, SHA-256 and atomic rename semantics of `LORA_FINALIZE`, then publish the cache marker. A transfer cannot publish after a failed verification or race a stale writer. Do not delete unrelated SFTP partials.

Keep failure details as allowlisted codes for unavailable mount, absent object, timeout, bad digest/size and unavailable runtime. Suppress raw shell diagnostics. Propagate native failures past `sync_missing_loras` to the API check and queued-run result, where they block prompt submission. Recheck ComfyUI requirements after successful synchronization. Retain existing generic-host error handling.

## Rollback

Keep the native transport isolated from the existing rclone/SFTP implementation. If the backend and bridge are incompatible, block drawing on that target with a reason. Do not silently activate the previous transfer behavior for Colab.
