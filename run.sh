#!/usr/bin/env bash
# 单任务入口；在切换脚本工作目录之前，先将相对路径解析为绝对路径.

# 开启严格模式，任何命令或管道中报错即退出
set -eo pipefail
if [ "$#" -ne 2 ]; then
    echo 'usage: run.sh <task_dir> <out_dir>' >&2
    exit 2
fi

# 预先解析输入/输出的绝对路径
input_dir="$(cd "$1" && pwd)"
mkdir -p "$2"
output_dir="$(cd "$2" && pwd)"

# 官方平台未预设授权变量；调用者显式配置的值优先。
export XILINXD_LICENSE_FILE="${XILINXD_LICENSE_FILE:-2100@vivado-lic.fpgachina.svc.cluster.local}"
export FLEXLM_TIMEOUT="${FLEXLM_TIMEOUT:-300000000}"
export EDA_TMP="${EDA_TMP:-/var/tmp/eda}"
# Keep per-task tool processes in this task's group for external timeout cleanup.
export FODEX_MANAGED_PROCESS_GROUP=1
export FODEX_OFFICIAL_RUN=1

# 定位并切到项目根目录
repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$repo_dir/serve/runtime_env.sh"
fodex_load_platform_env
cd "$repo_dir"

# 转入 Agent 主模块运行求解任务
exec python3 -B -m agent.main --input "$input_dir" --output "$output_dir"
