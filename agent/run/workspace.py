"""Small filesystem tools with explicit roots and bounded reads."""

from pathlib import Path
import os
import tempfile


# 沙箱工作区：统一约束在根目录下安全读写，防路径穿越
class Workspace:
    """Resolve every path under one root, including existing symlinks."""

    def __init__(self, root: Path):
        self.root = Path(root).resolve()

    # 解析子路径并防御越界逃逸
    def path(self, name: str) -> Path:
        path = (self.root / name).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("Path escapes the workspace")
        return path

    # 有界安全读取（限制单文件读取字节上限，自动兼容 UTF-8 BOM）
    def read(self, name: str, *, limit: int = 100_000) -> str:
        with self.path(name).open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError(f"Input exceeds {limit} bytes")
        return data.decode("utf-8-sig")

    # 原子安全写入（先落盘到临时文件再原子重命名，防止进程异常中断损坏文件）
    def write(self, name: str, content: str) -> Path:
        path = self.path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".fodex-", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(content)
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)
        return path
