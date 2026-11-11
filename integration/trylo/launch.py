"""Stdlib-only bootstrap for the graphical setup, before dependencies exist."""
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from fodex_trylo.setup_gui import main

if __name__ == "__main__":
    try:
        main(Path(__file__).resolve().parents[2], on_demand="--on-demand" in sys.argv[1:])
    except Exception as error:
        from tkinter import messagebox
        messagebox.showerror("Fodex · Trylo", "配置窗口未能打开：" + type(error).__name__)
