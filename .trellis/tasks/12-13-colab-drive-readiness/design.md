# Drawing lifecycle

## Transient recheck after successful provisioning

Keep only the prior binding for at most 60 seconds on inconclusive assignment, Drive transport or ComfyUI health checks. Report blocked, never ready. Use the existing worker backoff before the next claim. Fresh affirmative checks of ownership, assignment, service invocation, training, mount and health must match before any work resumes. Revoke on a substantive mismatch or expiry. A fresh explicit handoff may recognize only the verified website process on an otherwise idle GPU, with the known launch command, PID, port and an empty queue. Keep the normal explicit connection and current verification gate.

## Follow-up exception: explicit external handoff

The external short circuit stays in force except for a separate single-use, short-lived offer bound to the unique previously verified user, pinned website target and running external invocation. A configured paid owner further restricts the eligible user. Only an explicit authenticated same-origin confirmation may check the live assignment, actual pinned website login, hardware, compute occupancy and existing Drive mount. No paid capability is inherited. Recheck identity, training and mount during guarded operations. Loss of the binding invalidates readiness. Never use the external path for allocation, bridge setup, Drive authorization or training.

## Controller

Extend the single-worker `ColabService` and injected `ColabHost`. Keep the owner UUID gate, fixed `nai2` name, pinned host key, `root@127.0.0.1:2302`, A100/H100 selection, at most 12 attempts 300 seconds apart, and existing cancellation semantics. Retry allocation only after a transient failure and confirmed vacancy. Check the external controller before any GPU I/O and again at transitions. If external, conflicting, untrusted, training-active or unknown, stop without acquiring, probing the GPU, triggering the bridge, mounting, provisioning or releasing. Reconcile an in-flight paid request even after cancellation, without advancing to new mutations.

Keep assignment identity private. Derive an in-memory keyed fingerprint from the CLI assignment field already present in the session listing and compare it along with the verified bridge instance and GPU. A replacement of the same model is a different runtime. Bind pending work to an operation generation; invalidate late completions on replacement, expiry or loss of ownership. Never adopt an unproven session for drawing. Status reads reconcile existing state but do not launch mutations, and restart never replays a paid request.

## Browser and API

Extend `ColabStatus` and the checked TypeScript decoder together. Keep `GET /api/comfy/colab`, `POST .../start` and `POST .../cancel`. Distinguish allocated, bridging, SSH verified, checking Drive, awaiting consent, verifying mount, mount ready, provisioning, ready and blocked states. Map only allowlisted reasons and a billing warning. Keep the existing explicit Anima connect and host-key confirmation once mounted. Relate provisioning to the same owner, server, assignment and job; show final readiness only after the existing ComfyUI health check. Expire stale readiness, including when a mount is lost. Do not infer it from an older successful job.

Owner-only same-origin POST actions under `/api/comfy/colab/drive` initiate or retry a mount, obtain a consent entry and confirm the outstanding request. Bind confirmation to the authenticated owner, runtime and a fresh opaque request identifier with a monotonic expiry. No arbitrary URLs, paths, commands, session names or provider tokens in requests. Never put sensitive values in request paths. Only a separate no-store consent action may open the strictly validated HTTPS Google destination with no referrer or opener. Reject credentials, unexpected ports, ambiguous parameters, nested redirects and unapproved callback origins or paths. Unknown provider shapes fail closed. Do not accept a website callback as proof of consent. Discard the entry on confirmation, expiry, replacement or shutdown. A stale tab cannot confirm a newer request.

## Host boundary

Stage a repository-owned SSH-only bridge change for a future idle installation; require a compatible host before enabling acquisition. Do not edit installed shell scripts or units. Disable GPU rclone installation, configuration transfer and LoRA prefetch, preserving the pinned SSH setup.

Check `mountpoint -q /content/drive` plus readable expected `MyDrive/nai-colab/loras` location with bounded, fixed checks. Never enumerate private contents. Reuse a valid mount. Otherwise run the existing CLI's `drivemount -s nai2 /content/drive` behavior in an isolated backend child. Use its installed implementation with a process-local no-op history sink and browser suppression before executing, no controlling terminal, controlled stdin, bounded streams, clean environment and deadline. Fail closed if the installed interface cannot guarantee suppression. Never change shared CLI code or credentials. Do not forward raw output or exceptions to diagnostics. Wait for the owner before signaling the CLI; terminate and reap only this child on timeout or shutdown.

After confirmation, verify the real mount even when the child exits successfully. If propagation succeeded but the mount is absent, revalidate the same assignment and retry mounting once before requesting another consent. A fresh challenge still needs personal consent. An authorization retry cannot call allocation. Preserve the paid warning on all uncertain failures.

## Compatibility

Guard the actual pinned target server-side, including direct connection and provisioning paths, not just the panel button. Keep other hosts unchanged. Fail closed if host support is absent. Full integration with the live CLI, approved redirect shape and bridge installation requires a separately authorized idle window. Rollback disables new requests and invalidates pending consent without touching the rental.
