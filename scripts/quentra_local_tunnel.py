#!/usr/bin/env python3
"""Keep a Cloudflare quick tunnel open to the local Quentra backend.

Runs under systemd (quentra-local-tunnel.service). It starts cloudflared,
records the public URL in QUENTRA_TUNNEL_URL_FILE, probes it periodically and
exits when the tunnel stops answering so systemd restarts it with a fresh one.

Unlike scripts/quentra_tunnel_supervisor.py this never touches the Cloudflare
Worker deployment: it only exposes the local instance.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ORIGIN = os.environ.get("QUENTRA_LOCAL_ORIGIN", "http://127.0.0.1:8090").rstrip("/")
CLOUDFLARED = os.environ.get("QUENTRA_CLOUDFLARED", "/home/ubuntu/.local/bin/cloudflared")
URL_FILE = Path(os.environ.get("QUENTRA_TUNNEL_URL_FILE", "/home/ubuntu/quentra/Quentra/backend/runtime/public_url.txt"))
CHECK_INTERVAL = int(os.environ.get("QUENTRA_TUNNEL_CHECK_INTERVAL", "60"))
FAILURE_THRESHOLD = int(os.environ.get("QUENTRA_TUNNEL_FAILURE_THRESHOLD", "3"))
STARTUP_TIMEOUT = int(os.environ.get("QUENTRA_TUNNEL_STARTUP_TIMEOUT", "90"))
URL_PATTERN = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def log(message: str) -> None:
    print(f"[quentra-local-tunnel] {message}", flush=True)


def healthy(url: str) -> bool:
    try:
        request = urllib.request.Request(f"{url}/api/status", headers={"User-Agent": "quentra-local-tunnel"})
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status == 200
    except Exception:
        return False


def write_url(url: str | None) -> None:
    URL_FILE.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    URL_FILE.write_text(f"{url}\n# updated {stamp}\n" if url else f"# tunnel down since {stamp}\n")


def main() -> int:
    for _ in range(STARTUP_TIMEOUT):
        if healthy(ORIGIN):
            break
        time.sleep(1)
    else:
        log(f"local origin {ORIGIN} is not healthy; exiting for systemd retry")
        return 1

    process = subprocess.Popen(
        [CLOUDFLARED, "tunnel", "--no-autoupdate", "--url", ORIGIN],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    found: dict[str, str] = {}

    def pump() -> None:
        assert process.stdout is not None
        for line in process.stdout:
            sys.stdout.write(line)
            match = URL_PATTERN.search(line)
            if match and "url" not in found:
                found["url"] = match.group(0)

    threading.Thread(target=pump, daemon=True).start()

    deadline = time.time() + STARTUP_TIMEOUT
    while "url" not in found and process.poll() is None and time.time() < deadline:
        time.sleep(1)
    url = found.get("url")
    if not url:
        log("cloudflared did not publish a URL (rate limit or network); exiting for systemd retry")
        process.terminate()
        write_url(None)
        return 1

    # A fresh quick-tunnel hostname needs a few seconds before it resolves.
    for _ in range(30):
        if healthy(url):
            break
        time.sleep(2)
    write_url(url)
    log(f"public URL: {url}")

    failures = 0
    while process.poll() is None:
        time.sleep(CHECK_INTERVAL)
        if healthy(url):
            failures = 0
            continue
        if not healthy(ORIGIN):
            # The backend itself is down (restart/deploy). The tunnel is fine;
            # recreating it would only hand out a new public URL.
            log("local origin unavailable; keeping tunnel")
            failures = 0
            continue
        failures += 1
        log(f"health check failed ({failures}/{FAILURE_THRESHOLD})")
        if failures >= FAILURE_THRESHOLD:
            log("tunnel unhealthy; restarting")
            process.terminate()
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
            break
    write_url(None)
    return 1


if __name__ == "__main__":
    sys.exit(main())
