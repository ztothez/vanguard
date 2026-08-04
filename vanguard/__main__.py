from __future__ import annotations

import argparse
import json
import sys


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Vanguard — Fathom defense guard")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("monitor", help="Run one behavior check tick")
    sub.add_parser("serve", help="Loopback kill/status API (default :8766)")
    sub.add_parser("status", help="Kill file + last state")
    p_kill = sub.add_parser("kill", help="Engage kill (stop fathom-serve)")
    p_kill.add_argument("--reason", default="cli kill")
    p_clear = sub.add_parser("clear", help="Clear kill file")
    p_clear.add_argument("--restart", action="store_true")
    p_test = sub.add_parser("test-alert", help="Send Telegram + Discord + Cronitor test (no kill)")
    p_test.add_argument("--msg", default="", help="Optional custom message")
    args = p.parse_args(argv)

    if args.cmd == "monitor":
        from vanguard.monitor import run_monitor

        print(json.dumps(run_monitor(), indent=2)[:8000])
        return 0
    if args.cmd == "serve":
        from vanguard.server import serve

        serve()
        return 0
    if args.cmd == "status":
        from vanguard.config import load_config
        from vanguard import kill as kill_mod
        from pathlib import Path

        cfg = load_config()
        state = Path(cfg.get("state_file") or "")
        out = {
            "killed": kill_mod.is_killed(cfg),
            "kill": kill_mod.read_kill(cfg),
            "last_state": json.loads(state.read_text()) if state.is_file() else None,
        }
        print(json.dumps(out, indent=2)[:8000])
        return 0
    if args.cmd == "kill":
        from vanguard import kill as kill_mod

        print(json.dumps(kill_mod.engage(reason=args.reason, source="cli"), indent=2))
        return 0
    if args.cmd == "clear":
        from vanguard import kill as kill_mod

        print(json.dumps(kill_mod.clear(restart_fathom=args.restart), indent=2))
        return 0
    if args.cmd == "test-alert":
        from datetime import datetime, timezone

        from vanguard.config import cronitor_keys, load_config, load_secrets
        from vanguard import cronitor as cronitor_mod
        from vanguard import discord as dc
        from vanguard import telegram as tg

        cfg = load_config()
        secrets = load_secrets(cfg)
        api, ping = cronitor_keys(secrets)
        prefix = str(cfg.get("telegram_prefix") or "[Vanguard]")
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
        msg = args.msg or (
            f"TEST ALERT — Vanguard fan-out at {ts}. "
            "Telegram + Discord + Cronitor. No kill engaged."
        )
        out = {
            "telegram": tg.alert(secrets, msg, prefix=prefix),
            "discord": dc.alert(secrets, msg, prefix=prefix),
            "cronitor": cronitor_mod.ping(
                str(cfg.get("cronitor_monitor") or "fathom-ml-vanguard"),
                state="fail",
                msg=msg[:180],
                api_key=api,
                ping_key=ping,
            ),
        }
        print(json.dumps(out, indent=2))
        return 0 if out["telegram"].get("ok") or out["discord"].get("ok") else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
