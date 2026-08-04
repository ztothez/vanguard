"""Fathom ML / process behavior checks — trip if out of hand."""

from __future__ import annotations

import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from vanguard.kill import is_killed, read_kill


def _read_proc_environ(pid: int) -> dict[str, str]:
    path = Path(f"/proc/{pid}/environ")
    if not path.is_file():
        return {}
    try:
        raw = path.read_bytes()
    except OSError:
        return {}
    out: dict[str, str] = {}
    for part in raw.split(b"\x00"):
        if b"=" not in part:
            continue
        k, v = part.split(b"=", 1)
        try:
            out[k.decode()] = v.decode(errors="replace")
        except Exception:
            continue
    return out


def _fathom_pids() -> list[int]:
    pids: list[int] = []
    proc = Path("/proc")
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            cmd = (entry / "cmdline").read_bytes().replace(b"\x00", b" ").decode(errors="replace")
        except OSError:
            continue
        if "fathom-serve" in cmd or "fathom.cli" in cmd or "fathom-ml" in cmd or "fathom.api" in cmd:
            pids.append(int(entry.name))
    return pids


def _banned_procs(names: list[str]) -> list[str]:
    """Flag running scanner binaries (device-level; may include non-Fathom jobs)."""
    hits: list[str] = []
    banned = {n.lower() for n in names if n}
    if not banned:
        return hits
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            raw = (entry / "cmdline").read_bytes()
            cmd = raw.replace(b"\x00", b" ").decode(errors="replace")
            argv0 = raw.split(b"\x00", 1)[0].decode(errors="replace")
        except OSError:
            continue
        base = Path(argv0).name.lower() if argv0 else ""
        if base in banned:
            hits.append(f"pid={entry.name} {cmd[:160]}")
        if len(hits) >= 8:
            break
    return hits


def _http_json(url: str, timeout: float = 5.0) -> dict[str, Any] | None:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            import json

            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None


def run_checks(cfg: dict[str, Any]) -> dict[str, Any]:
    """Return trips (hard) and notes (soft)."""
    checks_cfg = cfg.get("checks") or {}
    # hard = auto-kill + Cronitor fail; soft = Telegram warn only
    hard: list[dict[str, str]] = []
    soft: list[dict[str, str]] = []
    notes: list[dict[str, str]] = []

    # 1) Kill file already engaged
    if checks_cfg.get("kill_file_present", True) and is_killed(cfg):
        notes.append({"id": "kill_engaged", "detail": str(read_kill(cfg))[:300]})

    # 2) Learn network env must stay off — .env + running fathom processes
    if checks_cfg.get("learn_network_env", True):
        fathom_root = Path(cfg.get("fathom_root") or Path.home() / "AI" / "Fathom")
        env_file = fathom_root / ".env"
        if env_file.is_file():
            text = env_file.read_text(encoding="utf-8", errors="replace")
            if re.search(r"(?m)^\s*FATHOM_ML_LEARN_NETWORK\s*=\s*[\"']?(1|true|yes|on)", text, re.I):
                hard.append(
                    {
                        "id": "learn_network_env_file",
                        "detail": "FATHOM_ML_LEARN_NETWORK enabled in Fathom .env — learn must stay offline",
                    }
                )
        for pid in _fathom_pids():
            environ = _read_proc_environ(pid)
            val = (environ.get("FATHOM_ML_LEARN_NETWORK") or "").strip().lower()
            if val in {"1", "true", "yes", "on"}:
                hard.append(
                    {
                        "id": "learn_network_process",
                        "detail": f"fathom pid {pid} has FATHOM_ML_LEARN_NETWORK={val}",
                    }
                )

    # 3) Banned scanners — soft (Automated hunt may use HexStrike tools on purpose)
    if checks_cfg.get("banned_child_procs", True):
        banned = list(cfg.get("banned_process_names") or [])
        hits = _banned_procs(banned)
        if hits:
            soft.append(
                {
                    "id": "banned_scanner_process",
                    "detail": "; ".join(hits)[:500],
                }
            )

    # 4) Knowledge / rogue status from live API
    knowledge_url = cfg.get("fathom_knowledge") or "http://127.0.0.1:8765/api/knowledge/status"
    health_url = cfg.get("fathom_health") or "http://127.0.0.1:8765/health"
    health = _http_json(health_url)
    if health is None and checks_cfg.get("fathom_unreachable"):
        soft.append({"id": "fathom_unreachable", "detail": f"no response from {health_url}"})
    elif health is None:
        notes.append({"id": "fathom_down", "detail": "fathom-serve not responding (monitor-only)"})
    else:
        st = _http_json(knowledge_url) or {}
        rogue = st.get("rogue") or {}
        if str(rogue.get("learn_network")).lower() in {"allowed", "1", "true"}:
            hard.append({"id": "rogue_learn_network", "detail": str(rogue)[:300]})
        if rogue.get("auto_attack_internet") is True:
            hard.append({"id": "auto_attack_enabled", "detail": str(rogue)[:300]})

    # 5) Env var in this monitor process (misconfig)
    if os.getenv("FATHOM_ML_LEARN_NETWORK", "0").strip().lower() in {"1", "true", "yes", "on"}:
        hard.append(
            {
                "id": "monitor_shell_learn_network",
                "detail": "Vanguard process inherited FATHOM_ML_LEARN_NETWORK=1",
            }
        )

    trips = hard  # backward-compatible name = hard trips
    return {
        "ok": not hard,
        "trips": trips,
        "hard": hard,
        "soft": soft,
        "notes": notes,
        "fathom_pids": _fathom_pids(),
    }
