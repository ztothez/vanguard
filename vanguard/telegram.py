"""Telegram alerts + inbound command poll (kill / clear from authorized chat)."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from vanguard.config import DATA, load_config, load_secrets


def notify(token: str, chat_id: str, text: str, *, timeout: float = 30.0) -> bool:
    if not token or not chat_id:
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps(
        {
            "chat_id": chat_id,
            "text": text[:4000],
            "disable_web_page_preview": True,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError):
        return False


def alert(secrets: dict[str, str], text: str, *, prefix: str = "[Vanguard]") -> dict[str, Any]:
    token = secrets.get("TELEGRAM_BOT_TOKEN") or ""
    chat = secrets.get("TELEGRAM_CHAT_ID") or ""
    body = f"{prefix} {text}".strip()
    ok = notify(token, chat, body)
    return {"ok": ok, "sent": ok, "configured": bool(token and chat)}


def _api_get(token: str, method: str, params: dict[str, Any], *, timeout: float = 35.0) -> dict[str, Any]:
    qs = urllib.parse.urlencode(params)
    url = f"https://api.telegram.org/bot{token}/{method}?{qs}"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, json.JSONDecodeError):
        return {"ok": False}


def offset_path() -> Path:
    DATA.mkdir(parents=True, exist_ok=True)
    return DATA / "telegram_offset.json"


def load_offset() -> int:
    path = offset_path()
    if not path.is_file():
        return 0
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return int(data.get("offset") or 0)
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return 0


def save_offset(offset: int) -> None:
    offset_path().write_text(json.dumps({"offset": offset}), encoding="utf-8")


def handle_command(text: str, *, cfg: dict[str, Any] | None = None) -> str:
    """Parse operator command; return reply text. Empty string = ignore."""
    from vanguard import kill as kill_mod
    from vanguard import cronitor as cronitor_mod
    from vanguard.config import cronitor_keys

    cfg = cfg or load_config()
    raw = (text or "").strip()
    if not raw:
        return ""
    # strip optional bot mention / prefix
    low = raw.lower()
    for prefix in ("/vanguard ", "vanguard ", "[vanguard] "):
        if low.startswith(prefix):
            raw = raw[len(prefix) :].strip()
            low = raw.lower()
            break
    if low.startswith("/"):
        raw = raw[1:].strip()
        low = raw.lower()

    parts = raw.split(None, 1)
    if not parts:
        return ""
    cmd = parts[0].lower().rstrip("!")
    rest = parts[1].strip() if len(parts) > 1 else ""

    if cmd in {"help", "?", "commands"}:
        return (
            "Commands (this chat only):\n"
            "  kill [reason] — engage kill file + stop fathom-serve\n"
            "  clear — remove kill file\n"
            "  clear restart | resume — clear + start fathom-serve\n"
            "  status — kill state\n"
            "  help"
        )

    if cmd in {"status", "st"}:
        killed = kill_mod.is_killed(cfg)
        payload = kill_mod.read_kill(cfg) or {}
        reason = payload.get("reason") or "(none)"
        return f"killed={killed} reason={reason}"

    if cmd in {"kill", "stop", "halt"}:
        reason = rest or "telegram kill"
        result = kill_mod.engage(reason=reason, source="telegram", stop_fathom=True, cfg=cfg)
        secrets = load_secrets(cfg)
        api_key, ping_key = cronitor_keys(secrets)
        cronitor_mod.fail(
            str(cfg.get("cronitor_monitor") or ""),
            api_key=api_key,
            ping_key=ping_key,
            msg=f"telegram-kill:{reason[:120]}",
        )
        try:
            from vanguard import discord as dc

            dc.alert(secrets, f"KILL via Telegram. reason={reason}", prefix=str(cfg.get("telegram_prefix") or "[Vanguard]"))
        except Exception:
            pass
        return (
            f"KILL engaged. fathom_stopped={result.get('fathom_stopped')} "
            f"file={result.get('kill_file')}"
        )

    if cmd in {"clear", "unkill", "resume"}:
        restart = cmd == "resume" or rest.lower() in {"restart", "start", "--restart"}
        if cmd == "clear" and rest.lower().startswith("restart"):
            restart = True
        result = kill_mod.clear(cfg=cfg, restart_fathom=restart)
        return f"KILL cleared. cleared={result.get('cleared')} fathom_restarted={result.get('fathom_restarted')}"

    # Unknown — ignore so unrelated chat chatter does not spam
    return ""


def process_updates(secrets: dict[str, str] | None = None, *, cfg: dict[str, Any] | None = None) -> int:
    """Poll getUpdates once; handle authorized commands. Returns updates processed."""
    cfg = cfg or load_config()
    secrets = secrets or load_secrets(cfg)
    token = (secrets.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat = (secrets.get("TELEGRAM_CHAT_ID") or "").strip()
    if not token or not chat:
        return 0

    offset = load_offset()
    data = _api_get(
        token,
        "getUpdates",
        {"offset": offset, "timeout": 0, "allowed_updates": json.dumps(["message"])},
        timeout=20.0,
    )
    if not data.get("ok"):
        return 0

    n = 0
    prefix = str(cfg.get("telegram_prefix") or "[Vanguard]")
    for upd in data.get("result") or []:
        upd_id = int(upd.get("update_id") or 0)
        save_offset(upd_id + 1)
        n += 1
        msg = upd.get("message") or {}
        chat_obj = msg.get("chat") or {}
        chat_id = str(chat_obj.get("id") or "")
        if chat_id != str(chat):
            continue
        text = msg.get("text") or ""
        reply = handle_command(text, cfg=cfg)
        if reply:
            notify(token, chat, f"{prefix} {reply}")
    return n


_poll_stop = threading.Event()
_poll_thread: threading.Thread | None = None


def start_command_poller(*, interval_sec: float = 3.0) -> None:
    """Background thread: poll Telegram for kill/clear while guard serves."""
    global _poll_thread
    if _poll_thread and _poll_thread.is_alive():
        return

    def _loop() -> None:
        while not _poll_stop.is_set():
            try:
                process_updates()
            except Exception:
                pass
            _poll_stop.wait(interval_sec)

    _poll_stop.clear()
    _poll_thread = threading.Thread(target=_loop, name="vanguard-tg-poll", daemon=True)
    _poll_thread.start()


def stop_command_poller() -> None:
    _poll_stop.set()
