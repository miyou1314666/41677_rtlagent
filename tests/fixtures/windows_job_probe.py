"""Real Windows Job Object cancellation fixture, launched with ``python -m``."""

import os
from pathlib import Path
import subprocess
import sys
import threading
import time

from adapter.windows.job import contain_current_process
from adapter.windows.protocol import write_json
from adapter.windows.worker import watch_request


def main():
    folder = Path(sys.argv[1])
    _handle = contain_current_process()  # 保持作业句柄有效，直到进程退出。
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    write_json(folder / "pid.json", {"child": child.pid})
    threading.Thread(target=watch_request, args=(folder, 30), daemon=True).start()
    time.sleep(60)


if __name__ == "__main__":
    main()
