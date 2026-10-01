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

# 定位并切到项目根目录
repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$repo_dir"

# 转入 Agent 主模块运行求解任务
exec python3 -B -m agent.main --input "$input_dir" --output "$output_dir"
