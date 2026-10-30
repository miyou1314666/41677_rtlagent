#!/usr/bin/env bash
# serve/start.sh -- bring up everything that has to stay resident, then return.
#
#   ./serve/start.sh            # returns 0 once every resident service is ready
#
# This is the one place resident processes are started, in both evaluation
# modes:
#
#   HTTP submission (primary)    the team runs this, then starts its HTTP API
#   container rebuild (fallback) the organisers run this once, then call
#                                run.sh / run_baseline.sh per task directly;
#                                the HTTP API is not started at all
#
# So anything run.sh depends on -- the inference service, and any resident
# engine of your own that run.sh talks to -- must be started here. A run.sh
# that only works after some manual step will not work in the fallback mode.
#
# The contract this script must keep:
#
#   * return 0 only when everything is ready to take a task, non-zero otherwise
#   * be idempotent: running it again while the services are up is a no-op
#   * detach every resident process into its own session (setsid). In the
#     fallback mode a timed-out run.sh is stopped by signalling its whole
#     process group; a resident process that shares that group would die with
#     the task. Started from here under setsid, it does not.
#
# Logs go to $SERVE_LOG_DIR (default $AGENT_TMP/serve-logs).
#
# Do not use `set -u` here, see the official API_CONTRACT.md section 10.

set -eo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/runtime_env.sh"
fodex_load_platform_env
LOG_DIR="${SERVE_LOG_DIR:-${AGENT_TMP:-/var/tmp}/serve-logs}"
MANIFEST_DEFAULTS="$(python3 - "$HERE/../manifest.json" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as source:
    manifest = json.load(source)
print(manifest["serving"]["port"])
print(manifest["model"]["name"])
PY
)"
mapfile -t defaults <<< "$MANIFEST_DEFAULTS"
LLM_PORT="${PORT:-${defaults[0]}}"
MODEL_NAME="${MODEL_NAME:-${defaults[1]}}"
START_TIMEOUT_S="${START_TIMEOUT_S:-900}"   # loading weights can take minutes

if ! [[ "$START_TIMEOUT_S" =~ ^[1-9][0-9]*$ ]]; then
    echo 'start.sh: START_TIMEOUT_S must be a positive integer' >&2
    exit 2
fi
if ! [[ "$LLM_PORT" =~ ^[0-9]+$ ]] || (( LLM_PORT < 1024 || LLM_PORT > 65535 )); then
    echo 'start.sh: PORT must be between 1024 and 65535' >&2
    exit 2
fi
export PORT="$LLM_PORT" MODEL_NAME
mkdir -p "$LOG_DIR"
# Serialize repeated starts; resident children must close this descriptor.
exec 9>"$LOG_DIR/start.lock"
flock -w "$START_TIMEOUT_S" 9

model_ready() {
    curl --noproxy '*' --connect-timeout 2 --max-time 2 -fsS "$1" 2>/dev/null |
        python3 -c 'import json, sys
try:
    models = json.load(sys.stdin)["data"]
    ready = any(model.get("id") == sys.argv[1] for model in models)
except (ValueError, KeyError, TypeError, AttributeError):
    ready = False
sys.exit(0 if ready else 1)' "$MODEL_NAME"
}

confirm_backend_identity() {
    curl --noproxy '*' --connect-timeout 2 --max-time 2 -fsS \
        "http://127.0.0.1:$LLM_PORT/props" 2>/dev/null |
        (cd "$HERE/.." && python3 -B -m serve.backend --manifest "$HERE/../manifest.json" --verify-operator)
}

# wait_ready <name> <url> <pid>: poll until <url> answers, the process dies, or
# the timeout runs out.
wait_ready() {
    local name="$1" url="$2" pid="$3" started=$SECONDS
    while ! model_ready "$url"; do
        if [ -n "$pid" ] && ! kill -0 "$pid" 2>/dev/null; then
            echo "start.sh: $name exited during startup, see $LOG_DIR/$name.log" >&2
            tail -n 20 "$LOG_DIR/$name.log" >&2 || true
            return 1
        fi
        if (( SECONDS - started >= START_TIMEOUT_S )); then
            echo "start.sh: $name not ready after ${START_TIMEOUT_S}s, see $LOG_DIR/$name.log" >&2
            return 1
        fi
        sleep 1
    done
    echo "start.sh: $name ready ($url)" >&2
}

# --- EDA scratch cleanup ---------------------------------------------------
#
# The image entrypoint (eda-entrypoint) runs this same loop, but Radeon Cloud
# replaces the container command with JupyterLab, so on the platform it may
# never have started. Start it here as well; flock keeps re-runs of this
# script from stacking copies, and running alongside the entrypoint's copy is
# harmless. Only directories whose whole subtree has been idle for two hours
# are removed, see the official API_CONTRACT.md section 9.

EDA_TMP="${EDA_TMP:-/var/tmp/eda}"
mkdir -p "$EDA_TMP"
setsid flock -n "$EDA_TMP/.cleanup.lock" bash -c '
    while :; do
        for d in "$1"/*/; do
            [ -d "$d" ] || continue
            [ -n "$(find "$d" -mmin -120 -print -quit 2>/dev/null)" ] && continue
            rm -rf "$d"
        done
        sleep 600
    done' cleanup "$EDA_TMP" >/dev/null 2>&1 </dev/null 9>&- &

# --- inference service ------------------------------------------------------

LLM_URL="http://127.0.0.1:$LLM_PORT/v1/models"
if model_ready "$LLM_URL"; then
    confirm_backend_identity
    echo "start.sh: llama.cpp already up on $LLM_PORT" >&2
else
    setsid "$HERE/llamacpp.sh" >"$LOG_DIR/llamacpp.log" 2>&1 </dev/null 9>&- &
    wait_ready llamacpp "$LLM_URL" "$!"
    confirm_backend_identity
fi

# --- your own resident processes -------------------------------------------
#
# If run.sh hands tasks to a resident engine instead of solving them itself,
# start that engine here, the same way: check whether it is already up,
# otherwise `setsid ... &` and wait_ready on its health URL.
