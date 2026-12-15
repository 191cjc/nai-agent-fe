# GPU Test Port-Lease Helper

`port_lease.py` codifies the non-production GPU bridge port isolation rules from
`AGENTS.md` (`127.0.0.1:2400–2410`; production drawing stays exclusively on
`127.0.0.1:2302` / `nai2`).

- **Never** allocates, probes, connects to, or releases a GPU, SSH tunnel, or
  systemd service.
- Detects busy local ports passively by reading `/proc/net/tcp` and
  `/proc/net/tcp6` (zero sockets opened).
- Stores private `0600` lease records under
  `${NAI_GPU_LEASE_DIR:-~/.local/state/nai-gpu-leases}` with `flock` locking.
- Never place prompts, tokens, or OAuth URLs in `--note`.

```sh
# After confirming GPU tier, scope, and release policy with the operator:
./scripts/gpu-test/port_lease.py pick --session nai3 --gpu L4 --release-policy release
./scripts/gpu-test/port_lease.py status
# After tearing down your own tunnel/runtime:
./scripts/gpu-test/port_lease.py release --session nai3
```
