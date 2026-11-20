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
setsid nohup "$dir/venv/bin/python" main.py --listen 127.0.0.1 --port "$port" \
  --disable-auto-launch > "$dir/comfyui.log" 2>&1 < /dev/null &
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

# Usage: bash -s -- <dir> <file> <sha256> <size>
# Exit 0 = verified file already present; 10 = upload needed (stale part removed).
LORA_CHECK = r"""
set -euo pipefail
dir="$1"; file="$2"; sha="$3"; size="$4"
target="$dir/ComfyUI/models/loras"
mkdir -p "$target"
cd "$target"
if [ -f "$file" ] && [ "$(stat -c %s "$file")" = "$size" ]; then
  if [ "$(cat ".$file.sha256" 2>/dev/null || true)" = "$sha" ] \
      || [ "$(sha256sum "$file" | cut -d' ' -f1)" = "$sha" ]; then
    printf '%s\n' "$sha" > ".$file.sha256"
    echo "[lora $file] already present"
    exit 0
  fi
fi
rm -f "$file.part"
echo "[lora $file] uploading from this server"
exit 10
"""

# Usage: bash -s -- <dir> <file> <sha256> <size>. Verifies <file>.part, then publishes.
LORA_FINALIZE = r"""
set -euo pipefail
dir="$1"; file="$2"; sha="$3"; size="$4"
cd "$dir/ComfyUI/models/loras"
if [ "$(stat -c %s "$file.part" 2>/dev/null || echo 0)" != "$size" ] \
    || [ "$(sha256sum "$file.part" | cut -d' ' -f1)" != "$sha" ]; then
  rm -f "$file.part"
  echo "[lora $file] verification failed"
  exit 33
fi
mv -f "$file.part" "$file"
printf '%s\n' "$sha" > ".$file.sha256"
echo "[lora $file] done"
"""
