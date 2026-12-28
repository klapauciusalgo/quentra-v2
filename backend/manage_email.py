#!/usr/bin/env python3
"""Admin: set up the mailbox that sends sign-in codes.

    python3 manage_email.py setup          asks for the SMTP settings and saves them on this server
    python3 manage_email.py test you@x.com sends a test message
    python3 manage_email.py status         shows the settings (never the password)
    python3 manage_email.py off            removes them: only wallets can sign in

Gmail: use a separate account with 2-step verification, and an app password
(myaccount.google.com/apppasswords), host smtp.gmail.com, port 587.
Changes apply immediately, no restart needed.
"""
from __future__ import annotations

import getpass
import json
import os
import sys

import mailer


def _ask(label: str, default: str = "") -> str:
    value = input(f"{label}{f' [{default}]' if default else ''}: ").strip()
    return value or default


def save(values: dict) -> None:
    folder = mailer.SETTINGS_FILE.parent
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    tmp = mailer.SETTINGS_FILE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(values, fh)
    os.replace(tmp, mailer.SETTINGS_FILE)


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "setup":
        host = _ask("SMTP host", "smtp.gmail.com")
        port = _ask("Port", "587")
        user = _ask("User name (for Gmail: the full address)")
        password = getpass.getpass("Password or API key (not shown): ").strip()
        if host == "smtp.gmail.com":
            password = password.replace(" ", "")  # Google shows app passwords in groups of four
        try:
            sender = mailer.normalize_email(_ask("Sender address", user))
            save({"host": host, "port": int(port), "user": user, "password": password, "from": sender})
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print("Saved. Now run: python3 manage_email.py test your@address")
        return 0
    if cmd == "test" and len(argv) == 2:
        try:
            mailer.send(mailer.normalize_email(argv[1]), "Quentra test email", "Email sign-in works on this server.\n",
                        "<p>Email sign-in works on this server.</p>")
        except (ValueError, mailer.MailError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print("Sent. Check the inbox and the spam folder.")
        return 0
    if cmd == "status":
        cfg = mailer.settings()
        print(f"on: {cfg.sender} via {cfg.host}:{cfg.port}" if cfg else "off: email sign-in is not set up")
        return 0
    if cmd == "off":
        mailer.SETTINGS_FILE.unlink(missing_ok=True)
        print("off" if not mailer.configured() else "still on: set through QUENTRA_SMTP_* environment variables")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
