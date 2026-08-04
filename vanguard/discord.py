"""Direct Discord webhook alerts (does not depend on Cronitor Discord integration)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlparse, urlunparse


def notify(webhook_url: str, content: str, *, timeout: float = 20.0) -> bool:
    if not webhook_url:
        return False
    parsed = urlparse(webhook_url.strip())
    host = parsed.netloc.lower()
    if host not in {"discord.com", "discordapp.com", "www.discord.com"}:
        return False
    # discord.com often returns Cloudflare 1010 to urllib; discordapp.com works
    if host in {"discord.com", "www.discord.com"}:
        parsed = parsed._replace(netloc="discordapp.com")
        webhook_url = urlunparse(parsed)
    # Discord content max ~2000
    payload = json.dumps(
        {
            "username": "Vanguard",
            "content": content[:1900],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (compatible; VanguardAlert/1.0)",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300 or resp.status == 204
    except urllib.error.HTTPError as e:
        # surface code for callers that inspect return — keep bool API
        notify.last_error = f"HTTP {e.code}"  # type: ignore[attr-defined]
        return False
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        notify.last_error = str(e)[:120]  # type: ignore[attr-defined]
        return False


def alert(secrets: dict[str, str], text: str, *, prefix: str = "[Vanguard]") -> dict[str, Any]:
    url = (
        secrets.get("DISCORD_WEBHOOK_URL")
        or secrets.get("DISCORD_WEBHOOK")
        or secrets.get("VANGUARD_DISCORD_WEBHOOK")
        or ""
    ).strip()
    body = f"{prefix} {text}".strip()
    if not url:
        return {"ok": False, "sent": False, "configured": False, "error": "no DISCORD_WEBHOOK_URL"}
    notify.last_error = None  # type: ignore[attr-defined]
    ok = notify(url, body)
    out: dict[str, Any] = {"ok": ok, "sent": ok, "configured": True}
    err = getattr(notify, "last_error", None)
    if not ok and err:
        out["error"] = err
    return out
