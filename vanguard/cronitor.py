"""Cronitor telemetry — prefer official Python SDK, then CLI, then HTTP."""

from __future__ import annotations

import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


def _state_name(state: str) -> str:
    s = (state or "run").strip().lower()
    if s in {"tick", "ok"}:
        return "ok"
    if s in {"run", "complete", "fail", "ok"}:
        return s
    return "run"


def ping(
    monitor: str,
    *,
    state: str = "run",
    msg: str = "",
    api_key: str = "",
    ping_key: str = "",
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Ping Cronitor monitor. state: run|complete|fail|ok|tick.

    ``ping_key`` / CRONITOR_SDK / CRONITOR_PING_API_KEY is the telemetry key
    used in ``https://cronitor.link/p/{key}/{monitor}``.
    ``api_key`` is the management key (optional for pings).
    """
    if not monitor:
        return {"ok": False, "skipped": True, "reason": "no monitor key"}

    st = _state_name(state)
    # Telemetry key preferred for /p/ pings
    telem = (ping_key or api_key or "").strip()
    sdk_err = ""

    # 1) Official Python SDK
    try:
        import cronitor

        if telem:
            cronitor.api_key = telem
        mon = cronitor.Monitor(monitor, api_key=telem or None)
        params: dict[str, Any] = {"state": st}
        if msg:
            params["message"] = msg[:200]
        resp = mon.ping(**params)
        ok = True
        status = getattr(resp, "status_code", None)
        if status is not None:
            ok = 200 <= int(status) < 300
        return {"ok": ok, "via": "sdk", "state": st, "status": status}
    except ImportError:
        sdk_err = "cronitor package not installed"
    except Exception as e:
        sdk_err = str(e)[:200]

    # 2) CLI
    cronitor_bin = shutil.which("cronitor")
    if cronitor_bin:
        cmd = [cronitor_bin, "ping", monitor, f"--{st}"]
        if msg:
            cmd.extend(["--msg", msg[:200]])
        # CLI -k wants API/telemetry key
        key_for_cli = telem or api_key
        if key_for_cli:
            cmd.extend(["-k", key_for_cli])
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=timeout, check=False
            )
            return {
                "ok": proc.returncode == 0,
                "via": "cli",
                "rc": proc.returncode,
                "stderr": (proc.stderr or "")[:200],
                "sdk_fallback": sdk_err or None,
            }
        except (OSError, subprocess.TimeoutExpired) as e:
            return {"ok": False, "via": "cli", "error": str(e)[:200], "sdk_fallback": sdk_err or None}

    # 3) HTTP telemetry URL
    if not telem:
        return {"ok": False, "via": "http", "error": "no CRONITOR_SDK / ping / api key", "sdk_fallback": sdk_err or None}
    path_mon = urllib.parse.quote(monitor, safe="")
    url = f"https://cronitor.link/p/{urllib.parse.quote(telem, safe='')}/{path_mon}"
    qs = {"state": st}
    if msg:
        qs["msg"] = msg[:200]
    url += "?" + urllib.parse.urlencode(qs)
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return {
                "ok": 200 <= resp.status < 300,
                "via": "http",
                "status": resp.status,
                "sdk_fallback": sdk_err or None,
            }
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as e:
        return {"ok": False, "via": "http", "error": str(e)[:200], "sdk_fallback": sdk_err or None}


def heartbeat(monitor: str, *, api_key: str = "", ping_key: str = "", msg: str = "vanguard ok") -> dict[str, Any]:
    return ping(monitor, state="ok", msg=msg, api_key=api_key, ping_key=ping_key)


def fail(monitor: str, *, api_key: str = "", ping_key: str = "", msg: str = "vanguard trip") -> dict[str, Any]:
    return ping(monitor, state="fail", msg=msg, api_key=api_key, ping_key=ping_key)
