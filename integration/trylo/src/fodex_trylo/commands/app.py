"""Windows connector CLI; MCP stdout is reserved for protocol messages."""
from __future__ import annotations

import json
import logging
from pathlib import Path

import typer

from fodex_trylo.config import Config
from fodex_trylo.service import Service
from fodex_trylo.commands.results import app as results_app

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
app = typer.Typer(help="Windows 原生 Fodex / Trylo 连接器", pretty_exceptions_show_locals=False)
app.add_typer(results_app, name="results")


@app.command()
def serve(config: Path = typer.Option(..., envvar="FODEX_TRYLO_CONFIG")):
    """提供 fodex_health、fodex_submit、fodex_status 三个 MCP 工具。"""
    import os
    from fodex_trylo.mcp_server import create_server
    os.environ["FODEX_TRYLO_MCP_SESSION"] = "1"
    create_server(Service(Config.load(config))).run(transport="stdio")


@app.command()
def health(config: Path = typer.Option(..., envvar="FODEX_TRYLO_CONFIG")):
    """只检查配置与调度器，不调用模型或 Vivado。"""
    typer.echo(json.dumps(Service(Config.load(config)).health(), ensure_ascii=False, indent=2))


@app.command()
def worker_start(config: Path = typer.Option(..., envvar="FODEX_TRYLO_CONFIG")):
    """从 MCP 外启动独立任务调度器，继承当前终端的内存凭据。"""
    from fodex_trylo.dispatcher_process import start_dispatcher
    try:
        result = start_dispatcher(Config.load(config))
    except RuntimeError as error:
        raise typer.BadParameter(str(error)) from None
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))


@app.command()
def worker_stop(config: Path = typer.Option(..., envvar="FODEX_TRYLO_CONFIG")):
    """停止接收后续任务；当前任务完成后退出，不取消或重跑已有任务。"""
    loaded = Config.load(config)
    loaded.runtime_root.mkdir(parents=True, exist_ok=True)
    (loaded.runtime_root / "dispatcher.stop").write_text("requested", encoding="utf-8")
    typer.echo("已请求调度器在当前任务结束后停止。")


@app.command()
def submit(prompt_file: Path = typer.Option(...), nonce: str = typer.Option(...),
           config: Path = typer.Option(..., envvar="FODEX_TRYLO_CONFIG"),
           deadline_s: int = typer.Option(900), title: str = typer.Option("")):
    result = Service(Config.load(config)).submit(
        prompt_file.read_text(encoding="utf-8"), nonce, "", deadline_s, title)
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))


@app.command()
def status(job_id: str = typer.Argument(...),
           config: Path = typer.Option(..., envvar="FODEX_TRYLO_CONFIG")):
    typer.echo(json.dumps(Service(Config.load(config)).status(job_id), ensure_ascii=False, indent=2))


@app.command()
def cancel(job_id: str = typer.Argument(...),
           config: Path = typer.Option(..., envvar="FODEX_TRYLO_CONFIG")):
    """取消已有任务，Windows 后端终止该题的整个进程树。"""
    loaded = Config.load(config)
    service = Service(loaded)
    row = service.store.get(job_id)
    if row["status"] not in ("queued", "running"):
        raise typer.BadParameter("该任务已经结束")
    (loaded.runtime_root / job_id / "cancel.request").write_text("user", encoding="utf-8")
    typer.echo("已请求取消；请继续查询原任务确认终态。")


if __name__ == "__main__":
    app()
