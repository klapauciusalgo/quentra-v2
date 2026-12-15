# ops

Deployment templates for the local Quentra instance. Copy them into place by hand; none contain secrets.

| File | Install to | Purpose |
|---|---|---|
| `quentra-local.service` | `/etc/systemd/system/` | FastAPI backend + built frontend on 127.0.0.1:8090 |
| `quentra-local-tunnel.service` | `/etc/systemd/system/` | Public cloudflared quick tunnel to :8090 |
| `quentra-local-mainnet.conf.example` | `/etc/systemd/system/quentra-local.service.d/mainnet.conf` | Opt-in Hyperliquid mainnet execution |
| `quentra-tunnel.service` | `/etc/systemd/system/` | Supervised tunnel (production) |
| `altseason-refresh.cron` | `crontab -e` (service user) | Daily altseason dashboard refresh |

After changing units: `sudo systemctl daemon-reload && sudo systemctl restart quentra-local`.
Paths assume the repo lives at `/home/ubuntu/quentra/Quentra`; adjust when deploying elsewhere.
