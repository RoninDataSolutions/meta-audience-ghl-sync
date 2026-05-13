"""
Shared helpers for the YogiSoul playbook scripts (Phases 1–4).

Each phase script bootstraps `sys.path` to import from backend/, prints a
preview of what it will do, prompts y/N, then executes. Output files land in
backend/scripts/out/ by default.
"""

import os
import sys
from datetime import datetime, timezone
from pathlib import Path


YOGISOUL_ACCOUNT_ID = "act_89313216"


def bootstrap_path() -> None:
    """Make backend/ importable when run as `python scripts/foo.py`."""
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here.parent))


def out_dir() -> Path:
    """Default output directory for CSVs and reports. Created if missing."""
    d = Path(__file__).resolve().parent / "out"
    d.mkdir(parents=True, exist_ok=True)
    return d


def today_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d")


def banner(title: str, sub: str | None = None) -> None:
    bar = "═" * 70
    print(f"\n{bar}\n  {title}")
    if sub:
        print(f"  {sub}")
    print(bar)


def section(title: str) -> None:
    print(f"\n── {title} " + "─" * max(0, 67 - len(title)))


def confirm(prompt: str = "Proceed?", default_no: bool = True) -> bool:
    """y/N prompt. Honors --yes / -y for non-interactive runs."""
    if any(a in ("-y", "--yes") for a in sys.argv):
        print(f"{prompt} [auto-yes via --yes]")
        return True
    suffix = " [y/N] " if default_no else " [Y/n] "
    try:
        ans = input(prompt + suffix).strip().lower()
    except (EOFError, KeyboardInterrupt):
        print("\nAborted.")
        return False
    if default_no:
        return ans in ("y", "yes")
    return ans not in ("n", "no")


def env_flag(name: str) -> bool:
    return os.environ.get(name, "").lower() in ("1", "true", "yes")
