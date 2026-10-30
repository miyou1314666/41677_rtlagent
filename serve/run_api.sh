#!/usr/bin/env bash
# Manage only the submission API; inference remains owned by serve/start.sh.
set -eo pipefail
repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$repo_dir/serve/runtime_env.sh"
fodex_load_platform_env
cd "$repo_dir"
exec "${FODEX_PYTHON:-python3}" -B -m serve.supervisor "$@"
