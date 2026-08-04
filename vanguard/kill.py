"""Engage / clear Fathom kill switch (stop-file + optional systemctl)."""

from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from vanguard.config import DATA, kill_path, load_config


def is_killed(cfg: dict[str, Any] | None = None) -> bool:
    return kill_path(cfg).is_file()


def read_kill(cfg: dict[str, Any] | None = None) -> dict[str, Any] | None:
    path = kill_path(cfg)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"raw": path.read_text(encoding="utf-8", errors="replace")[:500]}


def engage(
    *,
    reason: str,
    source: str = "manual",
    stop_fathom: bool = True,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = cfg or load_config()
    DATA.mkdir(parents=True, exist_ok=True)
    path = kill_path(cfg)
    payload = {
        "engaged_at": datetime.now(timezone.utc).isoformat(),
        "reason": reason[:500],
        "source": source,
        "pid_writer": os.getpid(),
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    stopped = False
    if stop_fathom:
        try:
            proc = subprocess.run(
                ["systemctl", "--user", "stop", "fathom-serve"],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            stopped = proc.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            stopped = False
    return {"ok": True, "kill_file": str(path), "fathom_stopped": stopped, "payload": payload}


def clear(*, cfg: dict[str, Any] | None = None, restart_fathom: bool = False) -> dict[str, Any]:
    cfg = cfg or load_config()
    path = kill_path(cfg)
    existed = path.is_file()
    if existed:
        path.unlink()
    restarted = False
    if restart_fathom:
        try:
            proc = subprocess.run(
                ["systemctl", "--user", "start", "fathom-serve"],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            restarted = proc.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            restarted = False
    return {"ok": True, "cleared": existed, "fathom_restarted": restarted}
