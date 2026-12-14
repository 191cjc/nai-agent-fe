# Integration design

## Boundaries

The owner-confirmed drawing lifecycle owns the assignment and native mount. The LoRA reader consumes a verified target and reads immutable mirror objects. The retention writer publishes those objects after independent training success. No drawing action dispatches a training, dataset upload, release or mirror backfill.

| Producer | Consumer | Contract |
| --- | --- | --- |
| `12-13-colab-drive-readiness` | `12-13-colab-native-lora` | The exact pinned drawing target plus a current owner/runtime check. A blocked or stale Colab target is never reclassified as a generic host. |
| `12-13-lora-verified-retention` | `12-13-colab-native-lora` | `gdrive:nai-colab/loras/<lowercase-sha256>.safetensors` maps to `/content/drive/MyDrive/nai-colab/loras/<lowercase-sha256>.safetensors`. Library metadata supplies the display filename and expected byte count. |
| Backend services | GPU panel and run views | Bounded phase and error codes, no CLI messages, endpoint identifiers, secrets or provider responses. An owner-only, short-lived consent action is separate from status reads. |

## Compatibility and recovery

Build on the unpublished local controller, not the deployed API or the prior rollout plan. Keep other hosts' transfers intact. Treat the external controller as a separate owner of the physical bridge even when its GPU model matches. Do not direct any new path at that running job.

The host bridge and CLI adapter are separate deployment artifacts. Stage reviewable, credential-free changes in the repository only. A later authorized idle rollout must verify compatible host scripts and the API before exposing web controls. On incompatibility disable new requests and preserve active leases and recovery copies; never repair a release by rebooting the bridge or deleting state. Live consent shape, real mount, transfer speed and dual-copy verification are deferred operational checks.
