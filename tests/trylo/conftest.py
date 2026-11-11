"""Test the integrated package, never the older externally installed connector."""
import os
from pathlib import Path
import sys

PACKAGE = Path(__file__).resolve().parents[2] / "integration/trylo/src"
sys.path.insert(0, str(PACKAGE))
os.environ["PYTHONPATH"] = str(PACKAGE)
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
