"""One-shot monitor tick: checks → Telegram / Cronitor → optional auto-kill."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from vanguard.checks import run_checks
from vanguard.config import DATA, cronitor_keys, load_config, load_secrets
from vanguard import cronitor as cronitor_mod
from vanguard import discord as dc
from vanguard import kill as kill_mod
from vanguard import telegram as tg


def run_monitor(*, auto_kill: bool | None = None) -> dict[str, Any]:
    cfg = load_config()
    secrets = load_secrets(cfg)
    DATA.mkdir(parents=True, exist_ok=True)
    monitor_key = str(cfg.get("cronitor_monitor") or "")
    api_key, ping_key = cronitor_keys(secrets)
    prefix = str(cfg.get("telegram_prefix") or "[Vanguard]")

    cronitor_mod.ping(
        monitor_key, state="run", msg="vanguard check", api_key=api_key, ping_key=ping_key
    )
    result = run_checks(cfg)
    do_kill = cfg.get("auto_kill_on_trip", True) if auto_kill is None else auto_kill

    actions: dict[str, Any] = {}
    hard = result.get("hard") or result.get("trips") or []
    soft = result.get("soft") or []

    if soft and not hard:
        soft_detail = "; ".join(f"{t['id']}:{t['detail']}" for t in soft)[:600]
        soft_msg = f"WARN (no auto-kill) — scanner/process note.\n{soft_detail}"
        actions["telegram_soft"] = tg.alert(secrets, soft_msg, prefix=prefix)
        actions["discord_soft"] = dc.alert(secrets, soft_msg, prefix=prefix)

    if hard:
        detail = "; ".join(f"{t['id']}:{t['detail']}" for t in hard)[:800]
        trip_msg = (
            f"TRIP — Fathom ML out of policy.\n{detail}\n"
            f"Kill: curl -X POST http://127.0.0.1:{cfg.get('guard_port', 8766)}/kill "
            f"-H 'Authorization: Bearer $VANGUARD_KILL_TOKEN'"
        )
        actions["telegram"] = tg.alert(secrets, trip_msg, prefix=prefix)
        actions["discord"] = dc.alert(secrets, trip_msg, prefix=prefix)
        actions["cronitor"] = cronitor_mod.fail(
            monitor_key, api_key=api_key, ping_key=ping_key, msg=detail[:180]
        )
        if do_kill and not kill_mod.is_killed(cfg):
            actions["kill"] = kill_mod.engage(
                reason=f"auto:{detail[:300]}",
                source="vanguard-monitor",
                stop_fathom=True,
                cfg=cfg,
            )
            tg.alert(secrets, f"AUTO-KILL engaged. reason={detail[:200]}", prefix=prefix)
    else:
        actions["cronitor"] = cronitor_mod.heartbeat(
            monitor_key,
            api_key=api_key,
            ping_key=ping_key,
            msg=f"ok hard=0 soft={len(soft)} notes={len(result['notes'])}",
        )

    report = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "ok": result["ok"],
        "trips": result["trips"],
        "hard": hard,
        "soft": soft,
        "notes": result["notes"],
        "fathom_pids": result["fathom_pids"],
        "killed": kill_mod.is_killed(cfg),
        "actions": actions,
    }
    state_path = Path(cfg.get("state_file") or (DATA / "state.json"))
    state_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
