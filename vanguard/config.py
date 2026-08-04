from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CFG = ROOT / "config.yaml"
DATA = ROOT / "data"


def load_config(path: Path | None = None) -> dict[str, Any]:
    p = path or DEFAULT_CFG
    cfg = yaml.safe_load(p.read_text(encoding="utf-8")) if p.is_file() else {}
    cfg = dict(cfg or {})
    # Env overrides
    if os.getenv("VANGUARD_KILL_FILE"):
        cfg["kill_file"] = os.environ["VANGUARD_KILL_FILE"]
    if os.getenv("CRONITOR_MONITOR"):
        cfg["cronitor_monitor"] = os.environ["CRONITOR_MONITOR"]
    if os.getenv("VANGUARD_AUTO_KILL"):
        cfg["auto_kill_on_trip"] = os.environ["VANGUARD_AUTO_KILL"].strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
    return cfg


def kill_path(cfg: dict[str, Any] | None = None) -> Path:
    cfg = cfg or load_config()
    return Path(cfg.get("kill_file") or (DATA / "fathom.kill")).expanduser()


def load_secrets(cfg: dict[str, Any] | None = None) -> dict[str, str]:
    """Merge hexstrike.env + Vanguard/.env + process env."""
    cfg = cfg or load_config()
    env: dict[str, str] = {}
    for path in (
        Path(cfg.get("secrets_file") or (Path.home() / "bb" / "secrets" / "hexstrike.env")),
        ROOT / ".env",
    ):
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    for k in (
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
        "CRONITOR_API_KEY",
        "CRONITOR_PING_API_KEY",
        "CRONITOR_SDK",  # telemetry / ping key (user alias)
        "DISCORD_WEBHOOK_URL",
        "DISCORD_WEBHOOK",
        "VANGUARD_DISCORD_WEBHOOK",
        "VANGUARD_KILL_TOKEN",
        "HTTP_PROXY",
        "HTTPS_PROXY",
    ):
        if k in os.environ and os.environ[k].strip():
            env[k] = os.environ[k].strip()
    # Cronitor system config
    cronitor_json = Path("/etc/cronitor/cronitor.json")
    if cronitor_json.is_file():
        try:
            import json

            data = json.loads(cronitor_json.read_text(encoding="utf-8"))
            if data.get("CRONITOR_API_KEY") and "CRONITOR_API_KEY" not in env:
                env["CRONITOR_API_KEY"] = str(data["CRONITOR_API_KEY"])
            if data.get("CRONITOR_PING_API_KEY") and "CRONITOR_PING_API_KEY" not in env:
                env["CRONITOR_PING_API_KEY"] = str(data["CRONITOR_PING_API_KEY"])
        except Exception:
            pass
    # Normalize: CRONITOR_SDK → ping telemetry key
    if env.get("CRONITOR_SDK") and not env.get("CRONITOR_PING_API_KEY"):
        env["CRONITOR_PING_API_KEY"] = env["CRONITOR_SDK"]
    return env


def cronitor_keys(secrets: dict[str, str] | None = None) -> tuple[str, str]:
    """Return (api_key, ping_key) for Cronitor calls."""
    secrets = secrets or load_secrets()
    api = (secrets.get("CRONITOR_API_KEY") or "").strip()
    ping = (
        (secrets.get("CRONITOR_PING_API_KEY") or "").strip()
        or (secrets.get("CRONITOR_SDK") or "").strip()
        or api
    )
    return api, ping
