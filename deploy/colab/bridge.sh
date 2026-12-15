#!/bin/bash
set -euo pipefail
umask 077
base=/var/lib/novelai/colab-bridge
cli=/var/lib/novelai/colab-cli
identity=/var/lib/novelai/.ssh/colab_ed25519
[[ $# == 1 && $1 == nai2 && $(<"$base/nai2.port") == 2302 ]] || exit 1
cd /var/lib/novelai
export SHELL=/bin/sh PYTHON_KEYRING_BACKEND=keyrings.alt.file.PlaintextKeyring
proxy=127.0.0.1:1081
if [[ -f $base/api_socks ]]; then proxy=$(<"$base/api_socks"); fi
[[ $proxy =~ ^127\.0\.0\.1:[1-9][0-9]{0,4}$ && ${proxy##*:} -le 65535 ]] || exit 1
export HTTPS_PROXY="socks5h://$proxy" HTTP_PROXY="socks5h://$proxy" ALL_PROXY="socks5h://$proxy"
export https_proxy=$HTTPS_PROXY http_proxy=$HTTP_PROXY all_proxy=$ALL_PROXY
export NO_PROXY=.colab.dev no_proxy=.colab.dev
if [[ -f $base/ws_socks ]]; then
  COLAB_WS_SOCKS=$(<"$base/ws_socks")
  export COLAB_WS_SOCKS
fi

sessions=$(timeout 40 "$cli/bin/colab" sessions </dev/null 2>/dev/null) || exit 1
if [[ $sessions == '[colab] No active sessions found on server.' ]]; then exit 0; fi
if [[ $sessions =~ ^\[colab\]\ Pruned\ [1-9][0-9]*\ stale\ local\ session\(s\)\.$'\n' ]]; then
  sessions=${sessions#*$'\n'}
fi
pattern='^\[nai2\] [A-Za-z0-9][A-Za-z0-9._-]{0,511} \| Hardware: (L4|A100|H100) \| Shape: (Standard|High-RAM) \| Variant: GPU$'
[[ $sessions =~ $pattern ]] || exit 0
unset sessions

work=$(mktemp -d "$base/.nai2.XXXXXXXX")
monitor_pid=
cleanup() {
  if [[ -n $monitor_pid ]]; then
    kill "$monitor_pid" 2>/dev/null || true
    wait "$monitor_pid" 2>/dev/null || true
  fi
  rm -f "$work/authorized_keys" "$work/known_hosts"
  rmdir "$work"
}
trap cleanup EXIT
/srv/novelai/current/apps/api/.venv/bin/python -IB "$base/export_keys.py" \
  /var/lib/novelai/comfy-keys "$work/authorized_keys" >/dev/null 2>&1
cat "$identity.pub" >> "$work/authorized_keys"
COLAB_CLI_REQUEST_TIMEOUT=10 "$cli/bin/python" -IBu "$base/nai2-monitor.py" \
  </dev/null 2>/dev/null &
monitor_pid=$!

{
  printf '%s\n' 'set -eu; umask 077; install -d -m 700 /root/.nai-bridge; cd /root/.nai-bridge'
  for key in host_ed25519 authorized_keys; do
    source=$base/$key
    if [[ $key == authorized_keys ]]; then source=$work/$key; fi
    printf 'base64 -d > %s <<"B64"\n' "$key"
    base64 -w76 "$source"
    printf 'B64\n'
  done
  cat "$base/remote-setup.sh"
} | /usr/bin/ssh -F /dev/null -i "$identity" -o IdentitiesOnly=yes -o BatchMode=yes \
  -o "ProxyCommand=$cli/bin/python $base/proxy.py nai2 $identity.pub" \
  -o StrictHostKeyChecking=accept-new -o "UserKnownHostsFile=$work/known_hosts" \
  -o LogLevel=ERROR -o ServerAliveInterval=20 -o ServerAliveCountMax=3 \
  -o ExitOnForwardFailure=yes -L 127.0.0.1:2302:127.0.0.1:2223 \
  root@colab-runtime 'bash -s >/dev/null 2>&1'
