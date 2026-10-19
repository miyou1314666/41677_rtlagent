#!/usr/bin/env bash
# Start the checked-in ROCm supervisor using already downloaded GGUF weights.
set -eo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "${FODEX_PYTHON:-python3}" -B "$HERE/llamacpp.py" "$@"
