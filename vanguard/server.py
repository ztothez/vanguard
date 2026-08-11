"""Loopback kill / status API — POST /kill to stop Fathom."""

from __future__ import annotations

import hmac
import json
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

from vanguard.config import load_config, load_secrets
from vanguard import kill as kill_mod
from vanguard import telegram as tg
from vanguard import cronitor as cronitor_mod
from vanguard.monitor import run_monitor


UI_DIR = Path(__file__).resolve().parent.parent / "ui"


def _json_response(handler: BaseHTTPRequestHandler, code: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, indent=2).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _auth_ok(handler: BaseHTTPRequestHandler, secrets: dict[str, str]) -> bool:
    expected = (secrets.get("VANGUARD_KILL_TOKEN") or "").strip()
    if not expected:
        return False
    auth = handler.headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        got = auth.split(" ", 1)[1].strip()
        return hmac.compare_digest(got, expected)
    # also accept X-Vanguard-Token
    got = (handler.headers.get("X-Vanguard-Token") or "").strip()
    return bool(got) and hmac.compare_digest(got, expected)


class GuardHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:  # quieter
        return

    def do_GET(self) -> None:  # noqa: N802
        cfg = load_config()
        path = urlparse(self.path).path
        if path == "/":
            self._serve_ui("index.html", "text/html; charset=utf-8")
            return
        if path == "/ui/styles.css":
            self._serve_ui("styles.css", "text/css; charset=utf-8")
            return
        if path == "/ui/app.js":
            self._serve_ui("app.js", "application/javascript; charset=utf-8")
            return
        if path == "/health":
            _json_response(
                self,
                200,
                {
                    "status": "ok",
                    "service": "vanguard",
                    "killed": kill_mod.is_killed(cfg),
                },
            )
            return
        if path == "/status":
            state_path = Path(cfg.get("state_file") or "")
            report: dict[str, Any] = {}
            if state_path.is_file():
                try:
                    report = json.loads(state_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    report = {}
            _json_response(
                self,
                200,
                {
                    "killed": kill_mod.is_killed(cfg),
                    "kill": kill_mod.read_kill(cfg),
                    **report,
                    "config": {
                        "guard_port": cfg.get("guard_port"),
                        "kill_file": cfg.get("kill_file"),
                        "cronitor_monitor": cfg.get("cronitor_monitor"),
                    },
                },
            )
            return
        _json_response(self, 404, {"error": "not found"})

    def _serve_ui(self, filename: str, content_type: str) -> None:
        """Serve the small, dependency-free operator console."""
        candidate = (UI_DIR / filename).resolve()
        if UI_DIR.resolve() not in candidate.parents or not candidate.is_file():
            _json_response(self, 404, {"error": "not found"})
            return
        body = candidate.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802
        cfg = load_config()
        secrets = load_secrets(cfg)
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            body = {}

        if path == "/check":
            if not _auth_ok(self, secrets):
                _json_response(self, 401, {"error": "unauthorized"})
                return
            report = run_monitor(auto_kill=bool(body.get("auto_kill", False)))
            _json_response(self, 200, report)
            return

        if path == "/kill":
            if not _auth_ok(self, secrets):
                _json_response(self, 401, {"error": "unauthorized — set VANGUARD_KILL_TOKEN"})
                return
            reason = str(body.get("reason") or "operator kill request")
            result = kill_mod.engage(
                reason=reason,
                source="api",
                stop_fathom=body.get("stop_fathom", True),
                cfg=cfg,
            )
            prefix = str(cfg.get("telegram_prefix") or "[Vanguard]")
            kill_msg = f"KILL via API. reason={reason}"
            tg.alert(secrets, kill_msg, prefix=prefix)
            from vanguard import discord as dc

            dc.alert(secrets, kill_msg, prefix=prefix)
            from vanguard.config import cronitor_keys

            api_key, ping_key = cronitor_keys(secrets)
            cronitor_mod.fail(
                str(cfg.get("cronitor_monitor") or ""),
                api_key=api_key,
                ping_key=ping_key,
                msg=f"kill:{reason[:120]}",
            )
            _json_response(self, 200, result)
            return

        if path == "/clear":
            if not _auth_ok(self, secrets):
                _json_response(self, 401, {"error": "unauthorized"})
                return
            result = kill_mod.clear(
                cfg=cfg,
                restart_fathom=bool(body.get("restart_fathom", False)),
            )
            tg.alert(
                secrets,
                f"KILL cleared. restart_fathom={body.get('restart_fathom', False)}",
                prefix=str(cfg.get("telegram_prefix") or "[Vanguard]"),
            )
            _json_response(self, 200, result)
            return

        _json_response(self, 404, {"error": "not found"})


def serve(host: str | None = None, port: int | None = None) -> None:
    cfg = load_config()
    host = host or str(cfg.get("guard_host") or "127.0.0.1")
    port = int(port or cfg.get("guard_port") or 8766)
    # Inbound Telegram: reply "kill" / "clear" in authorized chat
    tg.start_command_poller(interval_sec=float(cfg.get("telegram_poll_sec") or 3))
    httpd = ThreadingHTTPServer((host, port), GuardHandler)
    print(
        f"Vanguard guard on http://{host}:{port}  (POST /kill /clear /check; Telegram cmds)",
        flush=True,
    )
    httpd.serve_forever()
