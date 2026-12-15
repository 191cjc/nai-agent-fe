# Actual trainer lock inheritance review

Independent review found that inherited descriptors reached the historical
`accelerate launch` wrapper but might not reach the actual GPU trainer. Main
inspected only installed public Accelerate 1.15.0 source on the new GPU host.

`accelerate.commands.launch.simple_launcher` builds a command/environment using
`prepare_simple_launcher_cmd_env`, then calls:

```python
process = subprocess.Popen(cmd, env=current_env)
process.wait()
```

There is no `pass_fds`; Python closes nonstandard descriptors by default. A fake
trainer called directly by the controller cannot establish that an intervening
real launcher preserves locks. If controller and wrapper died while the actual
GPU trainer survived, a second process could otherwise acquire the shared lock.

The inspected public helper builds a normal single-process command as
`[sys.executable, training_script, *training_script_args]`. Relevant explicit
environment settings for the approved operation are:

- `ACCELERATE_USE_CPU=False`
- `ACCELERATE_MIXED_PRECISION=bf16`
- `ACCELERATE_DYNAMO_BACKEND=NO`
- `ACCELERATE_DYNAMO_MODE=default`
- `ACCELERATE_DYNAMO_USE_FULLGRAPH=False`
- `ACCELERATE_DYNAMO_USE_DYNAMIC=False`
- `ACCELERATE_DYNAMO_USE_REGIONAL_COMPILATION=False`
- `OMP_NUM_THREADS=8`

It does not set `MKL_NUM_THREADS`. GPU visibility is inherited for the all-GPU
selection on this fixed one-GPU host. Main authorized a bounded fix in the new
operation: invoke the actual Python trainer directly with identical training
arguments and equivalent environment, retaining explicit inherited operation
and GPU descriptors in that actual child. The old accepted automation is untouched.

The checker owns the final implementation and synthetic actual-command/orphan
lock verification. Live observations must additionally associate the held lock
with the actual trainer PID/start identity; do not claim completion from fakes.
