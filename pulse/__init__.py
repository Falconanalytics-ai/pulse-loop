"""Pulse loop: ask, listen, act, then check whether it worked."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = yaml.safe_load((ROOT / "config" / "settings.yaml").read_text("utf-8"))
