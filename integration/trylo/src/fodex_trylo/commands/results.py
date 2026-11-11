"""Result delivery commands; these never submit or execute an engine task."""
import json
from pathlib import Path

import typer

from fodex_trylo.config import Config
from fodex_trylo.service import Service

app = typer.Typer(help="查看和归档已有任务结果；不会调用模型或 Vivado。", pretty_exceptions_show_locals=False)


@app.command("list")
def list_results(config: Path = typer.Option(..., envvar="FODEX_TRYLO_CONFIG")):
    service = Service(Config.load(config))
    rows = service.store.list_jobs()
    typer.echo(json.dumps([{key: row[key] for key in
                           ("id", "sequence", "title", "status", "result_dir", "result_error")}
                          for row in rows], ensure_ascii=False, indent=2))


@app.command()
def publish(job_id: str = typer.Argument(...), title: str | None = typer.Option(None),
            config: Path = typer.Option(..., envvar="FODEX_TRYLO_CONFIG")):
    """归档单个已结束的任务，可为首次归档指定任务名。"""
    try:
        result = Service(Config.load(config)).publish(job_id, title)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from None
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))
    if result["publication_status"] != "published":
        raise typer.Exit(1)


@app.command()
def sync(config: Path = typer.Option(..., envvar="FODEX_TRYLO_CONFIG")):
    """归档所有已结束任务；已归档文件保持原样。"""
    results = Service(Config.load(config)).sync_results()
    typer.echo(json.dumps(results, ensure_ascii=False, indent=2))
    if any(result["publication_status"] != "published" for result in results):
        raise typer.Exit(1)
