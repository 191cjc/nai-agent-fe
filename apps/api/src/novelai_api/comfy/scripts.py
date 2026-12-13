"""Static remote shell scripts. Dynamic values are passed only as quoted positional args."""

# Usage: bash -s -- <install_dir|"">. Prints bounded key=value lines.
PROBE = r"""
set -u
dir="${1:-}"
if [ -z "$dir" ]; then
  if [ -d /hy-tmp ] && [ -w /hy-tmp ]; then
    dir=/hy-tmp/comfyui-nai
  else
    dir="$HOME/comfyui-nai"
  fi
fi
emit() { printf '%s=%s\n' "$1" "$(printf '%s' "$2" | tr -d '\r\n' | cut -c1-200)"; }
emit install_dir "$dir"
emit os "$(uname -srm 2>/dev/null)"
if command -v nvidia-smi >/dev/null 2>&1; then
  emit gpu "$(nvidia-smi --query-gpu=name,memory.total,driver_version \
    --format=csv,noheader,nounits 2>/dev/null | head -n1)"
  emit cuda "$(nvidia-smi 2>/dev/null | sed -n 's/.*CUDA Version: *\([0-9.]*\).*/\1/p' | head -n1)"
fi
if command -v python3 >/dev/null 2>&1; then
  emit python "$(python3 -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null)"
fi
emit git "$(git --version 2>/dev/null)"
probe_dir="$dir"
while [ ! -d "$probe_dir" ]; do probe_dir="$(dirname "$probe_dir")"; done
emit disk_free_kib "$(df -Pk "$probe_dir" 2>/dev/null | awk 'NR==2 {print $4}')"
if [ -f "$dir/ComfyUI/main.py" ]; then emit comfyui_installed 1; else emit comfyui_installed 0; fi
if [ -f "$dir/comfyui.pid" ] && kill -0 "$(cat "$dir/comfyui.pid" 2>/dev/null)" 2>/dev/null; then
  emit comfyui_running 1
else
  emit comfyui_running 0
fi
"""

# Usage: bash -s -- <dir> <comfy_repo_url> <comfy_ref|""> <pip_index|""> <torch_index>
# Installs git/venv prerequisites, ComfyUI, a venv (reusing system torch when it has
# CUDA) and ComfyUI requirements. Every stage is skipped when already satisfied.
BASE = r"""
set -euo pipefail
dir="$1"; repo="$2"; ref="$3"; pip_index="$4"; torch_index="$5"
log() { printf '[base] %s\n' "$*"; }
if ! command -v git >/dev/null 2>&1 && command -v apt-get >/dev/null 2>&1; then
  log "installing git"
  DEBIAN_FRONTEND=noninteractive apt-get update -qq >/dev/null 2>&1 || true
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git >/dev/null 2>&1 || true
fi
command -v git >/dev/null 2>&1 || { log "git is not available"; exit 21; }
command -v python3 >/dev/null 2>&1 || { log "python3 is not available"; exit 22; }
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  log "python3 >= 3.10 is required"; exit 22
fi
mkdir -p "$dir"
cd "$dir"
if [ -f ComfyUI/main.py ]; then
  log "ComfyUI already installed"
else
  log "cloning ComfyUI"
  rm -rf ComfyUI.partial
  if [ -n "$ref" ]; then
    git clone --quiet --depth 1 --branch "$ref" "$repo" ComfyUI.partial
  else
    git clone --quiet --depth 1 "$repo" ComfyUI.partial
  fi
  mv ComfyUI.partial ComfyUI
fi
venv_ok() { [ -x venv/bin/python ] && venv/bin/python -m pip --version >/dev/null 2>&1; }
if ! venv_ok; then
  log "creating virtual environment"
  rm -rf venv
  if ! python3 -m venv --system-site-packages venv >/dev/null 2>&1 || ! venv_ok; then
    # Rental images often ship python3 without ensurepip (Debian python3.X-venv)
    # but with a system pip: build the venv without pip and reuse the system one.
    rm -rf venv
    python3 -m venv --system-site-packages --without-pip venv \
      || { log "venv creation failed"; exit 23; }
    if ! venv_ok; then
      log "python3 -m pip is not available; install python3-pip or python3-venv"
      exit 23
    fi
    log "using system pip inside the virtual environment"
  fi
fi
py="$dir/venv/bin/python"
pip_install() {
  if [ -n "$pip_index" ]; then
    "$py" -m pip install --quiet --index-url "$pip_index" "$@"
  else
    "$py" -m pip install --quiet "$@"
  fi
}
if "$py" -c 'import sys, torch; sys.exit(0 if torch.cuda.is_available() else 1)' 2>/dev/null; then
  log "torch with CUDA already available"
else
  log "installing torch from $torch_index"
  "$py" -m pip install --quiet torch torchvision torchaudio --index-url "$torch_index"
fi
hash="$(sha256sum ComfyUI/requirements.txt | cut -d' ' -f1)"
if [ "$(cat .nai-requirements 2>/dev/null || true)" = "$hash" ]; then
  log "ComfyUI requirements already installed"
else
  log "installing ComfyUI requirements"
  pip_install -r ComfyUI/requirements.txt
  printf '%s\n' "$hash" > .nai-requirements
fi
"$py" -c 'import torch; print("[base] torch", torch.__version__, "cuda", torch.cuda.is_available())'
log "done"
"""

# Usage: bash -s -- <dir> <name> <git_url> <ref|""> <pip_index|""> <archive_url|"">
# GitHub nodes install from a source tarball (rental hosts often cannot git clone
# from GitHub); other hosts use a shallow git clone. ".nai-installed" marks success.
NODE = r"""
set -euo pipefail
dir="$1"; name="$2"; url="$3"; ref="$4"; pip_index="$5"; archive="${6:-}"
log() { printf '[node %s] %s\n' "$name" "$*"; }
cd "$dir/ComfyUI/custom_nodes"
if [ -d "$name/.git" ] || [ -f "$name/.nai-installed" ] \
    || { [ -d "$name" ] && [ -n "$(ls -A "$name" 2>/dev/null)" ]; }; then
  # Installs publish by an atomic rename, so an existing non-empty directory is
  # complete (custom images may carry nodes installed by other means).
  log "already installed"
elif [ -n "$archive" ]; then
  log "downloading source archive"
  rm -rf "$name.partial" "$name.tar.gz"
  curl -fsSL --retry 5 --retry-delay 5 --connect-timeout 30 -o "$name.tar.gz" "$archive"
  mkdir "$name.partial"
  tar -xzf "$name.tar.gz" -C "$name.partial" --strip-components=1
  rm -f "$name.tar.gz"
  printf '%s\n' "${ref:-HEAD}" > "$name.partial/.nai-installed"
  mv "$name.partial" "$name"
else
  log "cloning"
  rm -rf "$name.partial"
  if [ -n "$ref" ]; then
    git clone --quiet --depth 1 --branch "$ref" "$url" "$name.partial"
  else
    git clone --quiet --depth 1 "$url" "$name.partial"
  fi
  mv "$name.partial" "$name"
fi
if [ -f "$name/requirements.txt" ]; then
  hash="$(sha256sum "$name/requirements.txt" | cut -d' ' -f1)"
  if [ "$(cat "$name/.nai-requirements" 2>/dev/null || true)" != "$hash" ]; then
    log "installing requirements"
    if [ -n "$pip_index" ]; then
      "$dir/venv/bin/python" -m pip install --quiet --index-url "$pip_index" \
        -r "$name/requirements.txt"
    else
      "$dir/venv/bin/python" -m pip install --quiet -r "$name/requirements.txt"
    fi
    printf '%s\n' "$hash" > "$name/.nai-requirements"
  fi
fi
log "done"
"""

# Usage: bash -s -- <dir> <folder> <file> <url> <sha256|""> <size|"">
# Resumable download into <file>.part; verified size/hash before the atomic rename.
# A verified hash is remembered in .<file>.sha256 so reruns do not rehash 7 GB.
MODEL = r"""
set -euo pipefail
dir="$1"; folder="$2"; file="$3"; url="$4"; sha="$5"; size="$6"
log() { printf '[model %s] %s\n' "$file" "$*"; }
target_dir="$dir/ComfyUI/models/$folder"
mkdir -p "$target_dir"
cd "$target_dir"
current_size() { stat -c %s "$1" 2>/dev/null || echo 0; }
verify() {
  if [ -n "$size" ] && [ "$(current_size "$1")" != "$size" ]; then return 1; fi
  if [ -n "$sha" ]; then
    if [ "$1" = "$file" ] && [ "$(cat ".$file.sha256" 2>/dev/null || true)" = "$sha" ]; then
      return 0
    fi
    log "verifying sha256"
    [ "$(sha256sum "$1" | cut -d' ' -f1)" = "$sha" ] || return 1
  fi
  return 0
}
if [ -f "$file" ]; then
  if verify "$file"; then
    [ -z "$sha" ] || printf '%s\n' "$sha" > ".$file.sha256"
    log "already present"
    exit 0
  fi
  log "existing file failed verification; downloading again"
  rm -f "$file" "$file.part" ".$file.sha256"
fi
command -v curl >/dev/null 2>&1 || { log "curl is not available"; exit 31; }
if [ -n "$size" ] && [ "$(current_size "$file.part")" -ge "$size" ] 2>/dev/null; then
  log "partial file already complete"
else
  log "downloading (resuming at $(current_size "$file.part") bytes)"
  curl -fL --retry 5 --retry-delay 5 --connect-timeout 30 -sS -C - -o "$file.part" "$url" &
  pid=$!
  while kill -0 "$pid" 2>/dev/null; do
    sleep "${NAI_PROGRESS_INTERVAL:-10}"
    printf 'progress %s %s %s\n' "$file" "$(current_size "$file.part")" "${size:-0}"
  done
  wait "$pid" || { log "download failed"; exit 32; }
fi
if ! verify "$file.part"; then
  log "verification failed; discarding partial file"
  rm -f "$file.part"
  exit 33
fi
mv -f "$file.part" "$file"
[ -z "$sha" ] || printf '%s\n' "$sha" > ".$file.sha256"
log "done"
"""

# Usage: bash -s -- <dir> <port>
START = r"""
set -euo pipefail
dir="$1"; port="$2"
[ -f "$dir/ComfyUI/main.py" ] || { echo "[start] ComfyUI is not installed"; exit 41; }
cd "$dir"
if [ -f comfyui.pid ] && kill -0 "$(cat comfyui.pid)" 2>/dev/null; then
  echo "[start] ComfyUI already running"
  exit 0
fi
cd ComfyUI
extra=""
# Dynamic VRAM (newer ComfyUI) floods the log with host-buffer errors and roughly halves
# regional-sampling speed on the rental GPUs (verified 2026-11-26 / 11-30); turn it off
# when this ComfyUI version knows the flag.
if grep -q "disable-dynamic-vram" comfy/cli_args.py 2>/dev/null; then
  extra="--disable-dynamic-vram"
fi
setsid nohup "$dir/venv/bin/python" main.py --listen 127.0.0.1 --port "$port" \
  --disable-auto-launch $extra > "$dir/comfyui.log" 2>&1 < /dev/null &
printf '%s\n' "$!" > "$dir/comfyui.pid"
echo "[start] ComfyUI started"
"""

# Usage: bash -s -- <dir>
STOP = r"""
set -u
dir="$1"
if [ -f "$dir/comfyui.pid" ] && kill -0 "$(cat "$dir/comfyui.pid")" 2>/dev/null; then
  pid="$(cat "$dir/comfyui.pid")"
  kill "$pid" 2>/dev/null || true
  for _ in $(seq 1 20); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
  kill -9 "$pid" 2>/dev/null || true
  echo "[stop] ComfyUI stopped"
else
  echo "[stop] ComfyUI was not running"
fi
rm -f "$dir/comfyui.pid"
"""

# Usage: bash -s -- <dir>. Last lines of the ComfyUI log for failed startups.
LOG_TAIL = r"""
tail -n 40 "$1/comfyui.log" 2>/dev/null || true
"""

_LORA_ARGS = r"""
set -euo pipefail
dir="$1"; file="$2"; sha="$3"; size="$4"
target="$dir/ComfyUI/models/loras"
if [[ ${5:-} == native ]]; then
  [[ $sha =~ ^[0-9a-f]{64}$ && $file =~ ^[A-Za-z0-9][A-Za-z0-9._+-]{0,150}\.safetensors$ \
     && $size =~ ^[1-9][0-9]{0,9}$ && $size -le 4294967296 && ${6:-} =~ ^[0-9a-f]{32}$ \
     && $target != /content/drive/* \
     && $(realpath -m -- "$target") == "$target" ]] || exit 33
  part=".nai-lora-$6.part"
  pending=".nai-lora-$file.pending"
  lock_cache() {
    exec 9< .
    flock -w 10 9 || exit 124
  }
fi
"""

LORA_CHECK = _LORA_ARGS + r"""
mkdir -p "$target"
cd "$target"
if [[ ${5:-} == native ]]; then
  lock_cache
  [[ ! -L $file && ! -L .$file.sha256 ]] || exit 33
  rm -f -- "$pending"
  flock -u 9
fi
if [ -f "$file" ] && [ "$(stat -c %s "$file")" = "$size" ]; then
  if { [[ ${5:-} != native ]] && [ "$(cat ".$file.sha256" 2>/dev/null || true)" = "$sha" ]; } \
      || [ "$(sha256sum "$file" | cut -d' ' -f1)" = "$sha" ]; then
    if [[ ${5:-} == native ]]; then
      lock_cache
      rm -f -- ".$file.sha256"
      (set -C; printf '%s\n' "$sha" > ".$file.sha256")
    else
      printf '%s\n' "$sha" > ".$file.sha256"
    fi
    echo "[lora $file] already present"
    exit 0
  fi
fi
if [[ ${5:-} == native ]]; then
  lock_cache
  (set -C; printf '%s\n' "$6" > "$pending")
else
  rm -f "$file.part"
fi
echo "[lora $file] missing on this host"
exit 10
"""

LORA_FETCH_NATIVE = _LORA_ARGS + r"""
[[ ${5:-} == native ]] || exit 33
cd "$target"
umask 077
set -C
exec 3> "$part"
trap 'rm -f -- "$part"' EXIT
trap 'exit 1' HUP INT TERM
timeout -k 10 "$7" bash -c '
  set -euo pipefail
  drive=/content/drive
  mirror="$drive/MyDrive/nai-colab/loras"
  mounted() {
    mountpoint -q "$drive" && [[ -d $mirror && -r $mirror ]] || exit 31
  }
  mounted
  [[ $(realpath -e -- "$mirror") == "$mirror" ]] || exit 33
  source="$mirror/$1.safetensors"
  [[ ! -L $source ]] || exit 33
  if [[ ! -e $source ]]; then mounted; exit 32; fi
  [[ -f $source && $(stat -c %s -- "$source") == "$2" ]] || { mounted; exit 33; }
  dd if="$source" bs=1M count="$(( $2 + 1 ))" iflag=nofollow,nonblock,count_bytes status=none \
    || { mounted; exit 1; }
  mounted
' -- "$sha" "$size" >&3
trap - EXIT
"""

LORA_CLEANUP_NATIVE = _LORA_ARGS + r"""
[[ ${5:-} == native ]] || exit 33
cd "$target"
lock_cache
if [[ -f $pending && ! -L $pending && $(<"$pending") == "$6" ]]; then rm -f -- "$pending"; fi
rm -f -- "$part"
"""

LORA_FINALIZE = _LORA_ARGS + r"""
cd "$target"
case ${5:-} in
  native)
    trap 'rm -f -- "$part"' EXIT
    trap 'exit 1' HUP INT TERM
    [[ -f $part && ! -L $part && ! -L $file && ! -L .$file.sha256 ]] || exit 33 ;;
  drive) part="$file.drive.part" ;;
  *) part="$file.part" ;;
esac
if [ "$(stat -c %s "$part" 2>/dev/null || echo 0)" != "$size" ] \
    || [ "$(sha256sum "$part" | cut -d' ' -f1)" != "$sha" ]; then
  rm -f "$part"
  echo "[lora $file] verification failed"
  exit 33
fi
if [[ ${5:-} == native ]]; then
  mountpoint -q /content/drive || exit 31
  lock_cache
  [[ -f $pending && ! -L $pending && $(<"$pending") == "$6" ]] || exit 1
  rm -f -- "$pending" ".$file.sha256"
  mv -fT -- "$part" "$file"
else
  mv -f "$part" "$file"
fi
printf '%s\n' "$sha" > ".$file.sha256"
echo "[lora $file] done"
"""

# Usage: bash -s -- <dir> <file> <sha256> <size> <rclone source>. The rented host copies
# <source>/<sha256>.safetensors (the library's storage name, mirrored on Google Drive)
# into <file>.drive.part; LORA_FINALIZE then verifies and publishes it.
# Exit 11 = no rclone / remote not configured here, 12 = copy failed or wrong size; both
# mean "upload from this server instead". The copy has its own deadline, so no rclone
# process is left writing <file>.part when the caller falls back.
LORA_FETCH_DRIVE = r"""
set -uo pipefail
dir="$1"; file="$2"; sha="$3"; size="$4"; source="$5"
cd "$dir/ComfyUI/models/loras" || exit 12
if ! command -v rclone >/dev/null 2>&1; then
  echo "[lora $file] rclone not installed on this host"
  exit 11
fi
if ! rclone listremotes 2>/dev/null | grep -Fxq "${source%%:*}:"; then
  echo "[lora $file] rclone remote ${source%%:*}: not configured on this host"
  exit 11
fi
part="$file.drive.part"
rm -f "$part"
echo "[lora $file] fetching from ${source%%:*}: on the rented host"
timeout -k 10 "${NAI_LORA_FETCH_TIMEOUT:-1800}" rclone copyto "$source/$sha.safetensors" "$part" \
  --retries 2 --low-level-retries 3 --log-level ERROR >/dev/null 2>&1
status=$?
if [ "$status" -ne 0 ] || [ "$(stat -c %s "$part" 2>/dev/null || echo 0)" != "$size" ]; then
  rm -f "$part"
  echo "[lora $file] not available from ${source%%:*}: (status $status)"
  exit 12
fi
echo "[lora $file] fetched"
"""

# LoRA training ------------------------------------------------------------------------
# Usage: bash -s -- <install_dir> <job_id>. Locates sd-scripts, its Python and the base
# checkpoint, creates the job directory and prints bounded key=value lines.
# Exit 20 = trainer missing, 21 = base checkpoint missing.
TRAIN_PREPARE = r"""
set -u
dir="$1"; job="$2"
emit() { printf '%s=%s\n' "$1" "$(printf '%s' "$2" | tr -d '\r\n' | cut -c1-300)"; }
trainer=""
for candidate in "$HOME/sd-scripts" /root/sd-scripts "$dir/sd-scripts"; do
  if [ -f "$candidate/sdxl_train_network.py" ]; then trainer="$candidate"; break; fi
done
[ -n "$trainer" ] || { echo "[train] sd-scripts not found"; exit 20; }
py=""
for candidate in "$trainer/venv/bin/python" "$HOME/miniconda3/bin/python" \
    /root/miniconda3/bin/python \
    "$(command -v python3 2>/dev/null || true)"; do
  if [ -n "$candidate" ] && [ -x "$candidate" ] \
      && "$candidate" -c 'import torch, accelerate, safetensors' >/dev/null 2>&1; then
    py="$candidate"; break
  fi
done
[ -n "$py" ] || { echo "[train] no Python with torch/accelerate for sd-scripts"; exit 20; }
ckpt="$dir/ComfyUI/models/checkpoints/NoobAI-XL-v1.1.safetensors"
if [ ! -f "$ckpt" ]; then
  ckpt="$(find "$dir/ComfyUI/models/checkpoints" -maxdepth 1 -iname '*noob*.safetensors' \
    2>/dev/null | sort | head -n1)"
fi
[ -n "$ckpt" ] && [ -f "$ckpt" ] || { echo "[train] base checkpoint not found"; exit 21; }
root="$HOME"
for candidate in /root/autodl-tmp /hy-tmp; do
  if [ -d "$candidate" ] && [ -w "$candidate" ]; then root="$candidate"; break; fi
done
work="$root/nai-train/$job"
mkdir -p "$work/out" "$work/logs"
emit workdir "$work"
emit trainer "$trainer"
emit python "$py"
emit checkpoint "$ckpt"
emit disk_free_kib "$(df -Pk "$work" 2>/dev/null | awk 'NR==2 {print $4}')"
"""

# Usage: bash -s -- <workdir> <trainer> <python> <checkpoint> <output_name> <epochs>
#   <dim>
#   <alpha> <unet_lr> <te_lr> <batch> <resolution> <save_every> <repeats> <seed>
# Unpacks dataset.tar (NNNN.png + NNNN.txt) and starts the trainer detached.
TRAIN_LAUNCH = r"""
set -euo pipefail
work="$1"; trainer="$2"; py="$3"; ckpt="$4"; name="$5"; epochs="$6"; dim="$7"; alpha="$8"
unet_lr="$9"; te_lr="${10}"; batch="${11}"; reso="${12}"; every="${13}"; repeats="${14}"
seed="${15}"
cd "$work"
if [ -f train.pid ] && kill -0 "$(cat train.pid)" 2>/dev/null; then
  echo "[train] already running"; exit 0
fi
rm -rf img exit_code
mkdir -p "img/${repeats}_data"
tar -xf dataset.tar -C "img/${repeats}_data"
rm -f dataset.tar
count="$(find "img/${repeats}_data" -maxdepth 1 -name '*.png' | wc -l)"
[ "$count" -gt 0 ] || { echo "[train] dataset is empty"; exit 22; }
cat > run.sh <<RUN
#!/bin/bash
cd "$trainer"
export OMP_NUM_THREADS=8 HF_ENDPOINT=https://hf-mirror.com
"$py" sdxl_train_network.py --pretrained_model_name_or_path "$ckpt" \
  --train_data_dir "$work/img" --output_dir "$work/out" --output_name "$name" \
  --logging_dir "$work/logs" \
  --resolution $reso,$reso --enable_bucket --min_bucket_reso 512 --max_bucket_reso 2048 \
  --bucket_no_upscale \
  --caption_extension .txt --shuffle_caption --keep_tokens 1 \
  --network_module networks.lora --network_dim $dim --network_alpha $alpha \
  --text_encoder_lr $te_lr \
  --cache_latents --cache_latents_to_disk --train_batch_size $batch --max_train_epochs $epochs \
  --save_every_n_epochs $every --optimizer_type AdamW --learning_rate $unet_lr \
  --unet_lr $unet_lr \
  --lr_scheduler cosine --lr_warmup_steps 70 --min_snr_gamma 5 \
  --mixed_precision bf16 --save_precision fp16 --save_model_as safetensors \
  --sdpa --gradient_checkpointing --max_data_loader_n_workers 4 \
  --persistent_data_loader_workers \
  --seed $seed > "$work/train.log" 2>&1
echo \$? > "$work/exit_code"
RUN
setsid nohup bash run.sh > /dev/null 2>&1 < /dev/null &
printf '%s\n' "$!" > train.pid
echo "[train] started with $count images"
"""

# Usage: bash -s -- <workdir>. Numbers and output file names only; never raw log text.
TRAIN_STATUS = r"""
set -u
work="$1"
[ -d "$work" ] || { echo "state=missing"; exit 0; }
cd "$work"
if [ -f exit_code ]; then
  echo "state=exited"; printf 'exit_code=%s\n' "$(tr -dc '0-9' < exit_code | cut -c1-5)"
elif [ -f train.pid ] && kill -0 "$(cat train.pid)" 2>/dev/null; then
  echo "state=running"
else
  echo "state=lost"
fi
if [ -f train.log ]; then
  line="$(tail -c 65536 train.log | tr '\r' '\n' | grep -a 'steps:' | tail -n1)"
  steps="$(printf '%s' "$line" | grep -o '[0-9]\+/[0-9]\+ \[' | tail -n1 | tr -d ' [')"
  [ -n "$steps" ] && printf 'steps=%s\n' "$steps"
  loss="$(printf '%s' "$line" | grep -o 'avr_loss=[0-9.e+-]\+' | tail -n1 | cut -d= -f2)"
  [ -n "$loss" ] && printf 'loss=%s\n' "$loss"
  epoch="$(tail -c 65536 train.log | tr '\r' '\n' | grep -a -o 'epoch [0-9]\+/[0-9]\+' \
    | tail -n1 | cut -d' ' -f2 | cut -d/ -f1)"
  [ -n "$epoch" ] && printf 'epoch=%s\n' "$epoch"
fi
for file in out/*.safetensors; do
  [ -f "$file" ] && printf 'file=%s %s\n' "$(stat -c %s "$file")" "$(basename "$file")"
done
exit 0
"""

# Usage: bash -s -- <workdir>. Stops the detached trainer's process group.
TRAIN_STOP = r"""
set -u
cd "$1" 2>/dev/null || exit 0
if [ -f train.pid ]; then
  pid="$(cat train.pid)"
  kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
  for _ in $(seq 1 30); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
  kill -KILL -- "-$pid" 2>/dev/null || true
fi
[ -f exit_code ] || echo 143 > exit_code
echo "[train] stopped"
"""


# Anima v1.0 LoRA training (sd-scripts anima_train_network.py, networks.lora_anima) ----
# Usage: bash -s -- <install_dir> <job_id>.
# Exit 20 = sd-scripts / anima_train_network.py missing, 21 = Anima UNet/Qwen3/VAE missing.
TRAIN_ANIMA_PREPARE = r"""
set -u
dir="$1"; job="$2"
emit() { printf '%s=%s\n' "$1" "$(printf '%s' "$2" | tr -d '\r\n' | cut -c1-300)"; }
trainer=""
for candidate in "$HOME/sd-scripts" /root/sd-scripts "$dir/sd-scripts" /content/tr/sd-scripts; do
  if [ -f "$candidate/anima_train_network.py" ]; then trainer="$candidate"; break; fi
done
[ -n "$trainer" ] || { echo "[train] sd-scripts anima_train_network.py not found"; exit 20; }
py=""
for candidate in "$trainer/venv/bin/python" "$dir/venv/bin/python" /content/tr/venv/bin/python \
    "$HOME/miniconda3/bin/python" /root/miniconda3/bin/python \
    "$(command -v python3 2>/dev/null || true)"; do
  if [ -n "$candidate" ] && [ -x "$candidate" ] \
      && "$candidate" -c 'import torch, accelerate, safetensors' >/dev/null 2>&1; then
    py="$candidate"; break
  fi
done
[ -n "$py" ] || { echo "[train] no Python with torch/accelerate for Anima sd-scripts"; exit 20; }
find_file() {
  for candidate in "$@"; do
    if [ -f "$candidate" ]; then printf '%s' "$candidate"; return 0; fi
  done
  return 1
}
unet="$(find_file \
  "$dir/ComfyUI/models/diffusion_models/anima-base-v1.0.safetensors" \
  /content/tr/models/anima/diffusion_models/anima-base-v1.0.safetensors || true)"
qwen3="$(find_file \
  "$dir/ComfyUI/models/text_encoders/qwen_3_06b_base.safetensors" \
  /content/tr/models/anima/text_encoders/qwen_3_06b_base.safetensors || true)"
vae="$(find_file \
  "$dir/ComfyUI/models/vae/qwen_image_vae.safetensors" \
  /content/tr/models/anima/vae/qwen_image_vae.safetensors || true)"
[ -n "$unet" ] && [ -n "$qwen3" ] && [ -n "$vae" ] \
  || { echo "[train] Anima base models (UNet/Qwen3/VAE) not found"; exit 21; }
root="$HOME"
for candidate in /root/autodl-tmp /hy-tmp /content/tr; do
  if [ -d "$candidate" ] && [ -w "$candidate" ]; then root="$candidate"; break; fi
done
work="$root/nai-train/$job"
mkdir -p "$work/out" "$work/logs"
emit workdir "$work"
emit trainer "$trainer"
emit python "$py"
emit unet "$unet"
emit qwen3 "$qwen3"
emit vae "$vae"
emit disk_free_kib "$(df -Pk "$work" 2>/dev/null | awk 'NR==2 {print $4}')"
"""

# Usage: bash -s -- <workdir> <trainer> <python> <unet> <qwen3> <vae> <output_name>
#   <epochs> <dim> <alpha> <lr> <batch> <resolution> <save_every> <repeats> <seed>
TRAIN_ANIMA_LAUNCH = r"""
set -euo pipefail
work="$1"; trainer="$2"; py="$3"; unet="$4"; qwen3="$5"; vae="$6"; name="$7"
epochs="$8"; dim="$9"; alpha="${10}"; lr="${11}"; batch="${12}"; reso="${13}"
every="${14}"; repeats="${15}"; seed="${16}"
cd "$work"
if [ -f train.pid ] && kill -0 "$(cat train.pid)" 2>/dev/null; then
  echo "[train] already running"; exit 0
fi
rm -rf img exit_code
mkdir -p img/data
tar -xf dataset.tar -C img/data
rm -f dataset.tar
count="$(find img/data -maxdepth 1 -name '*.png' | wc -l)"
[ "$count" -gt 0 ] || { echo "[train] dataset is empty"; exit 22; }
cat > dataset.toml <<TOML
[general]
caption_extension = ".txt"
keep_tokens = 1
enable_bucket = true
min_bucket_reso = 512
max_bucket_reso = 2048
bucket_no_upscale = true

[[datasets]]
resolution = $reso
batch_size = $batch

  [[datasets.subsets]]
  image_dir = "$work/img/data"
  num_repeats = $repeats
TOML
cat > run.sh <<RUN
#!/bin/bash
cd "$trainer"
export PYTHONUNBUFFERED=1 OMP_NUM_THREADS=4 HF_ENDPOINT=https://hf-mirror.com
"$py" anima_train_network.py \
  --pretrained_model_name_or_path "$unet" \
  --qwen3 "$qwen3" --vae "$vae" \
  --dataset_config "$work/dataset.toml" --output_dir "$work/out" --output_name "$name" \
  --logging_dir "$work/logs" --save_model_as safetensors \
  --network_module networks.lora_anima --network_dim $dim --network_alpha $alpha \
  --network_train_unet_only \
  --learning_rate $lr --optimizer_type AdamW8bit --lr_scheduler cosine --lr_warmup_steps 50 \
  --timestep_sampling sigmoid --discrete_flow_shift 1.0 \
  --max_train_epochs $epochs --save_every_n_epochs $every \
  --mixed_precision bf16 --gradient_checkpointing \
  --cache_latents --cache_latents_to_disk \
  --cache_text_encoder_outputs --cache_text_encoder_outputs_to_disk \
  --vae_chunk_size 64 --vae_disable_cache \
  --max_data_loader_n_workers 4 --persistent_data_loader_workers \
  --seed $seed > "$work/train.log" 2>&1
echo \$? > "$work/exit_code"
RUN
setsid nohup bash run.sh > /dev/null 2>&1 < /dev/null &
printf '%s\n' "$!" > train.pid
echo "[train] started Anima with $count images"
"""
