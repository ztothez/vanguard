# Vanguard, device defense guard for Fathom

Monitors Fathom ML / rogue behavior. Alerts via **Telegram** (same bot as `~/bb`), heartbeats / fails via **Cronitor**, and exposes a **loopback kill API** so you can stop Fathom with one request.

## Layout

| Path | Role |
|------|------|
| `config.yaml` | Checks, ports, Cronitor monitor name |
| `.env` | `VANGUARD_KILL_TOKEN` (mode 600) |
| `data/fathom.kill` | Kill switch file, Fathom refuses work when present |
| `vanguard/` | monitor, checks, telegram, cronitor, kill API |

## Commands

Uses Fathom’s venv (PyYAML):

```bash
cd ~/AI/Vanguard
PY=~/AI/Fathom/.venv/bin/python

$PY -m vanguard monitor          # one check tick
$PY -m vanguard serve            # http://127.0.0.1:8766
$PY -m vanguard status
$PY -m vanguard kill --reason 'manual'
$PY -m vanguard clear --restart
```

## Operator UI

Run `serve` and open [http://127.0.0.1:8766/](http://127.0.0.1:8766/). The local redline console shows the latest perimeter state, hard trips, soft signals, and Fathom process status. Enter `VANGUARD_KILL_TOKEN` in the operator controls to run an authenticated kill, clear, or manual check.

## Kill via request

```bash
set -a && . ~/AI/Vanguard/.env && set +a

curl -sS -X POST http://127.0.0.1:8766/kill \
  -H "Authorization: Bearer $VANGUARD_KILL_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"reason":"operator stop"}'

# Resume
curl -sS -X POST http://127.0.0.1:8766/clear \
  -H "Authorization: Bearer $VANGUARD_KILL_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"restart_fathom":true}'
```

Also: `GET /health` · `GET /status` · `POST /check` (auth)

## What trips a hard kill

- `FATHOM_ML_LEARN_NETWORK` enabled in Fathom `.env` or fathom process
- Rogue status claiming auto-attack / learn network allowed

Soft Telegram warn only: nuclei/sqlmap/ffuf/masscan processes (Automated hunt may use tools).

## Cronitor

Create a monitor named `fathom-ml-vanguard` (or set `cronitor_monitor` / `CRONITOR_MONITOR`).

In `~/AI/Vanguard/.env`:

| Var | Role |
|-----|------|
| `CRONITOR_SDK` | Telemetry / ping key (used for heartbeats) |
| `CRONITOR_API_KEY` | Management API key (optional for pings) |

Also reads `/etc/cronitor/cronitor.json`. Pings go through the **cronitor** Python SDK (`pip install cronitor` in Fathom venv).

## Systemd (user)

```bash
cp ~/AI/Vanguard/systemd/*.service ~/AI/Vanguard/systemd/*.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now vanguard-guard.service
systemctl --user enable --now vanguard-monitor.timer
```

## Telegram

Reuses `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` from `~/bb/secrets/hexstrike.env` (or `~/AI/Vanguard/.env`).

Outbound: alerts on trips / kill / clear.

**Inbound** (while `vanguard serve` / `vanguard-guard.service` is running): message the bot **from the authorized chat only**:

| Message | Effect |
|---------|--------|
| `kill` or `kill <reason>` | Write kill file + `systemctl --user stop fathom-serve` |
| `clear` | Remove kill file |
| `clear restart` or `resume` | Clear + start `fathom-serve` |
| `status` | Report killed state |
| `help` | List commands |

Unknown chatter is ignored (no spam). Other chats are ignored.

## Discord (direct webhook, recommended)

Cronitor only posts to Discord if you attach a Discord integration to the monitor in the Cronitor UI. Vanguard also posts **directly** when you set:

```bash
# ~/AI/Vanguard/.env
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...
```

Create webhook: Discord channel → Edit channel → Integrations → Webhooks → New Webhook → Copy URL.

Test fan-out (no kill):

```bash
cd ~/AI/Vanguard && set -a && . ./.env && set +a
PYTHONPATH=$PWD ~/AI/Fathom/.venv/bin/python -m vanguard test-alert
```
