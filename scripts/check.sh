#!/usr/bin/env bash
# Unified, low-impact, offline verification gate for nai-agent-fe.
# Usage: scripts/check.sh [fast|security|changed|full] [--parallel]
set -euo pipefail

mode="${1:-fast}"
parallel=0
if [[ "${2:-}" == "--parallel" ]]; then
  parallel=1
elif [[ $# -gt 1 ]]; then
  echo "Usage: $0 [fast|security|changed|full] [--parallel]" >&2
  exit 2
fi

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
api_dir="$repo_root/apps/api"
web_dir="$repo_root/apps/web"
api_python="${NAI_API_PYTHON:-$api_dir/.venv/bin/python}"
ruff_bin="${NAI_RUFF_BIN:-$(dirname -- "$api_python")/ruff}"

if [[ ! -x "$api_python" ]]; then
  echo "Missing API Python at $api_python (set NAI_API_PYTHON to override)." >&2
  exit 1
fi
if [[ ! -x "$ruff_bin" ]]; then
  echo "Missing Ruff at $ruff_bin (install --extra lint or set NAI_RUFF_BIN)." >&2
  exit 1
fi

priority=()
if command -v nice >/dev/null 2>&1; then
  priority+=(nice -n 15)
fi
if command -v ionice >/dev/null 2>&1; then
  priority+=(ionice -c 2 -n 7)
fi

run_scrubbed() {
  local -a unset_args=()
  local key
  while IFS='=' read -r key _; do
    if [[ "$key" == NAI_* || "$key" == "OPENAI_API_KEY" || "$key" == "CODEX_API_KEY" ]]; then
      unset_args+=(-u "$key")
    fi
  done < <(env)
  "${priority[@]}" env "${unset_args[@]}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH="$api_dir/src" \
    "$@"
}

run_ruff() {
  echo "==> ruff check (src tests)"
  (cd "$api_dir" && "${priority[@]}" "$ruff_bin" check --no-cache src tests)
}

run_pytest() {
  echo "==> pytest $*"
  (cd "$api_dir" && run_scrubbed "$api_python" -m pytest -q -p no:cacheprovider "$@")
}

run_deploy_tests() {
  echo "==> deploy unittest"
  (cd "$repo_root" && run_scrubbed python3 -B -m unittest discover -s deploy/tests -p 'test_*.py')
}

run_web_test() {
  echo "==> web node --test"
  (cd "$web_dir" && "${priority[@]}" npm test --silent)
}

run_web_typecheck() {
  echo "==> web typecheck"
  (cd "$web_dir" && "${priority[@]}" npm run typecheck --silent)
}

run_web_lint() {
  echo "==> web lint"
  (cd "$web_dir" && "${priority[@]}" npm run lint --silent)
}

case "$mode" in
  fast)
    run_ruff
    run_pytest -m "(unit or contract) and not slow"
    run_deploy_tests
    run_web_test
    run_web_typecheck
    ;;
  security)
    run_pytest -m "security or migration"
    ;;
  changed)
    mapfile -t changed < <(
      git -C "$repo_root" status --porcelain | awk '{print $NF}' | sort -u
    )
    if [[ ${#changed[@]} -eq 0 ]]; then
      echo "No local changes detected; nothing to run."
      exit 0
    fi
    need_api=0; need_web=0; need_deploy=0
    declare -a api_targets=()
    for f in "${changed[@]}"; do
      case "$f" in
        apps/api/tests/test_*.py)
          need_api=1; [[ -f "$repo_root/$f" ]] && api_targets+=("$repo_root/$f") ;;
        apps/api/tests/*|apps/api/pyproject.toml)
          need_api=1 ;;
        apps/api/*)
          need_api=1 ;;
        apps/web/*)
          need_web=1 ;;
        deploy/*|scripts/*)
          need_deploy=1 ;;
      esac
    done
    if [[ $need_api -eq 1 ]]; then
      run_ruff
      if [[ ${#api_targets[@]} -gt 0 ]]; then
        run_pytest "${api_targets[@]}"
      else
        run_pytest -m "(unit or contract) and not slow"
      fi
    fi
    [[ $need_deploy -eq 1 ]] && run_deploy_tests
    if [[ $need_web -eq 1 ]]; then
      run_web_test
      run_web_typecheck
    fi
    ;;
  full)
    run_ruff
    if [[ $parallel -eq 1 ]]; then
      run_pytest -n 2
    else
      run_pytest
    fi
    run_deploy_tests
    run_web_test
    run_web_lint
    if command -v uv >/dev/null 2>&1; then
      echo "==> uv lock --check --offline"
      (cd "$api_dir" && "${priority[@]}" uv lock --check --offline)
    fi
    ;;
  *)
    echo "Unknown mode: $mode. Use fast|security|changed|full." >&2
    exit 2
    ;;
esac
echo "==> check ($mode) passed"
