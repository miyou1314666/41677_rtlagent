"""First-run configuration and credential entry, using Windows Python's Tk."""
from __future__ import annotations

import os
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from fodex_trylo.setup_support import discover, state_root


class SetupWindow:
    def __init__(self, workspace: Path, *, on_demand=False):
        if os.name == "nt":
            import ctypes
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except (AttributeError, OSError):
                ctypes.windll.user32.SetProcessDPIAware()
        self.workspace = workspace.resolve()
        self.on_demand = on_demand
        self.root = tk.Tk()
        self.root.title("Fodex · Trylo 本机连接")
        self.root.minsize(660, 300)
        self.root.resizable(True, False)
        self.events = queue.Queue()
        self.busy = False
        self.last_pending_check = 0
        self.pending_text = tk.StringVar(value="")
        self.values = {key: tk.StringVar(value=value) for key, value in discover(self.workspace).items()}
        self.key = tk.StringVar()
        self.status = tk.StringVar(value=("收到 Fodex 任务。请输入密钥并启动，原题将自动继续；关闭窗口则取消本次启动。" if on_demand else
                                         "选择本机工具路径，保存后即可在 Trylo 中调用 Fodex。"))
        frame = ttk.Frame(self.root, padding=24)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text="连接本机 Fodex", font=("Microsoft YaHei UI", 16, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
        ttk.Label(frame, text=self.workspace.name, wraplength=540).grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(0, 18))
        self.advanced = ttk.Frame(frame)
        self.advanced.grid(row=3, column=0, columnspan=3, sticky="ew")
        self.advanced.columnconfigure(1, weight=1)
        self.advanced_button = ttk.Button(frame, text="高级设置：路径与模型", command=self.toggle_advanced)
        self.advanced_button.grid(row=2, column=0, columnspan=3, sticky="w", pady=(0, 10))
        for row, (name, label) in enumerate((("python", "Windows Python"), ("vivado", "Vivado 安装目录"),
                                             ("trylo", "Trylo 安装目录"), ("url", "Fodex 模型 API 地址"),
                                             ("model", "Fodex 模型名称")), start=2):
            ttk.Label(self.advanced, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12), pady=7)
            ttk.Entry(self.advanced, textvariable=self.values[name], width=42).grid(row=row, column=1, sticky="ew", pady=7)
            if name in ("python", "vivado", "trylo"):
                ttk.Button(self.advanced, text="选择…", command=lambda name=name: self.browse(name)).grid(
                    row=row, column=2, padx=(10, 0))
        ttk.Label(self.advanced, text="API 兼容方式").grid(row=7, column=0, sticky="w", pady=7)
        ttk.Combobox(self.advanced, textvariable=self.values["compatibility"], state="readonly",
                     values=("qwen_budget", "openai"), width=28).grid(row=7, column=1, sticky="w")
        ttk.Label(self.advanced, text="千问选 qwen_budget；其他兼容服务按其文档选择。", wraplength=420).grid(
            row=8, column=1, columnspan=2, sticky="w", pady=(0, 10))
        ttk.Label(frame, text="Fodex API 密钥").grid(row=9, column=0, sticky="w", pady=7)
        self.key_entry = ttk.Entry(frame, textvariable=self.key, show="●", width=42)
        self.key_entry.grid(row=9, column=1, columnspan=2, sticky="ew")
        ttk.Label(frame, text="路径和模型设置保存在当前 Windows 用户目录；密钥只在内存中使用，不保存。",
                  wraplength=710).grid(row=10, column=0, columnspan=3, sticky="w", pady=(10, 14))
        controls = ttk.Frame(frame)
        controls.grid(row=11, column=0, columnspan=3, sticky="w")
        self.buttons = []
        for label, callback in (("启动 Fodex", lambda: self.begin(True)),
                                 ("仅保存并连接 MCP", lambda: self.begin(False)),
                                 ("停止服务", self.stop), ("打开 Trylo", self.open_trylo)):
            if on_demand and label != "启动 Fodex":
                continue
            button = ttk.Button(controls, text=label, command=callback)
            button.pack(side="left", padx=(0, 10))
            self.buttons.append(button)
        ttk.Label(frame, textvariable=self.status, wraplength=710, justify="left").grid(
            row=12, column=0, columnspan=3, sticky="w", pady=(18, 6))
        ttk.Label(frame, text=("启动成功后窗口自动关闭，Trylo 将继续处理原题。" if on_demand else
                              "首次连接后在 Trylo 打开此工作区，新建 Code 会话或重新连接 MCP。"),
                  wraplength=710).grid(row=13, column=0, columnspan=3, sticky="w")
        ttk.Label(frame, textvariable=self.pending_text, wraplength=710).grid(
            row=14, column=0, columnspan=3, sticky="w", pady=(6, 0))
        ttk.Button(controls, text="取消" if on_demand else "关闭", command=self.close).pack(side="left")
        self.advanced.grid_remove()
        if any(not self.values[name].get() for name in ("python", "vivado", "trylo")):
            self.advanced.grid()
        self.root.update_idletasks()
        width = min(max(660, self.root.winfo_reqwidth()), self.root.winfo_screenwidth() - 40)
        height = min(max(300, self.root.winfo_reqheight()), self.root.winfo_screenheight() - 80)
        self.root.geometry(f"{width}x{height}+{max(0, (self.root.winfo_screenwidth()-width)//2)}+{max(0, (self.root.winfo_screenheight()-height)//2)}")
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(100, self.drain)

    def toggle_advanced(self):
        if self.advanced.winfo_manager():
            self.advanced.grid_remove()
        else:
            self.advanced.grid()
        self.root.update_idletasks()
        self.root.geometry(f"{self.root.winfo_width()}x{min(self.root.winfo_reqheight(), self.root.winfo_screenheight()-80)}")

    def browse(self, name):
        if name == "python":
            value = filedialog.askopenfilename(title="选择 Windows Python", filetypes=[("Python", "python.exe"), ("Executable", "*.exe")])
        else:
            value = filedialog.askdirectory(title="选择 " + ("Vivado" if name == "vivado" else "Trylo") + " 安装目录")
        if value:
            self.values[name].set(value)

    def begin(self, start):
        if self.busy:
            return
        settings = {key: var.get() for key, var in self.values.items()}
        key = self.key.get().strip()
        from fodex_trylo.setup_actions import session_status
        if start and not key and not session_status(self.workspace)["session_ready"]:
            self.status.set("请先输入 Fodex 的 API 密钥；它与 Trylo 自己的模型设置相互独立。")
            self.key_entry.focus_set()
            return
        self.key.set("")
        self.busy = True
        for button in self.buttons:
            button.configure(state="disabled")
        self.status.set("正在检查配置并准备连接，请稍候。首次缺少依赖时会联网安装。")

        def work():
            from fodex_trylo.setup_actions import configure, start_session
            secret = key
            try:
                value = configure(settings, self.workspace, lambda text: self.events.put(("status", text)))
                self.events.put(("settings", value))
                if start:
                    result = start_session(value, self.workspace, secret)
                    from fodex_trylo.on_demand import StartupRequests
                    from fodex_trylo.config import Config
                    from fodex_trylo.service import Service
                    StartupRequests(self.workspace).resume(Service(Config.load(state_root(self.workspace) / "connector.json")))
                    self.events.put(("started", None))
                else:
                    self.events.put(("status", "配置已保存，三个 MCP 工具连接成功。输入密钥并点击“保存并启动”后才会执行题目。"))
            except Exception as error:
                # Known validation errors contain no credential; other failures report only a type.
                text = str(error) if isinstance(error, (ValueError, RuntimeError)) else type(error).__name__
                self.events.put(("status", "未完成：" + text))
                self.events.put(("configure_error", None))
            finally:
                secret = ""
                self.events.put(("done", None))

        threading.Thread(target=work, daemon=True).start()

    def drain(self):
        now = time.monotonic()
        if now - self.last_pending_check >= 1:
            self.last_pending_check = now
            if (state_root(self.workspace) / "startup.sqlite3").is_file():
                from fodex_trylo.on_demand import StartupRequests
                count = StartupRequests(self.workspace).pending_count()
                self.pending_text.set(f"待启动任务：{count} 个。点击启动后继续原题；关闭窗口则取消尚未提交的任务。" if count else "")
        show = state_root(self.workspace) / "show-setup.request"
        if show.exists():
            show.unlink(missing_ok=True)
            self.root.deiconify()
            self.root.lift()
            self.key_entry.focus_set()
        while True:
            try:
                kind, data = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "status":
                self.status.set(data)
            elif kind == "configure_error":
                self.advanced.grid()
                self.root.update_idletasks()
                self.root.geometry(f"{self.root.winfo_width()}x{min(self.root.winfo_reqheight(), self.root.winfo_screenheight()-80)}")
            elif kind == "settings":
                for name, value in data.items():
                    self.values[name].set(value)
            elif kind == "started":
                # Admission was handed off by the worker before this event.
                # Destroy only the UI; the independent service keeps running.
                self.key.set("")
                self.root.destroy()
                return
            elif kind == "done":
                self.busy = False
                for button in self.buttons:
                    button.configure(state="normal")
        self.root.after(100, self.drain)

    def stop(self):
        from fodex_trylo.setup_actions import request_stop
        request_stop(self.workspace)
        self.status.set("已请求停止。当前任务结束后服务退出；不会取消、重新提交或重复调用模型。")

    def open_trylo(self):
        executable = Path(self.values["trylo"].get()) / "trylo-desktop.exe"
        if not executable.is_file():
            self.status.set("请选择正确的 Trylo 安装目录。")
            return
        os.startfile(executable)

    def close(self):
        if self.busy:
            self.status.set("配置操作正在进行，请等待结果后再关闭。")
            return
        self.key.set("")
        pending = state_root(self.workspace) / "startup.sqlite3"
        if pending.is_file():
            from fodex_trylo.on_demand import StartupRequests
            from fodex_trylo.setup_actions import session_status
            requests = StartupRequests(self.workspace)
            if session_status(self.workspace)["session_ready"]:
                from fodex_trylo.config import Config
                from fodex_trylo.service import Service
                requests.resume(Service(Config.load(state_root(self.workspace) / "connector.json")))
            else:
                requests.cancel_waiting()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main(workspace: Path, *, on_demand=False):
    if os.name != "nt":
        raise RuntimeError("This entry is for Windows")
    from fodex_trylo.on_demand import SingleSetupWindow
    with SingleSetupWindow(workspace) as acquired:
        if acquired:
            SetupWindow(workspace, on_demand=on_demand).run()
        else:
            (state_root(workspace) / "show-setup.request").touch()
