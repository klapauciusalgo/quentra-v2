#!/usr/bin/env python3
"""Admin: give a wallet or email account the Pro plan, take it back, or list Pro accounts.

    python3 manage_plans.py pro 0xABC... [--note "paid via X DM, Dec 2026"]
    python3 manage_plans.py regular 0xABC...
    python3 manage_plans.py show 0xABC...
    python3 manage_plans.py pro someone@example.com   (they must have signed in once)
    python3 manage_plans.py list

Everyone is Regular until set here. The change applies on their next
request; no restart and no new sign-in needed.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone

from mailer import normalize_email
from hyperliquid_info import normalize_address
from wallet_store import WalletStore


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("pro", "regular", "show"):
        p = sub.add_parser(name)
        p.add_argument("address")
        if name == "pro":
            p.add_argument("--note", default=None)
    sub.add_parser("list")
    args = ap.parse_args(argv)
    store = WalletStore()

    if args.cmd == "list":
        rows = store.plans()
        if not rows:
            print("No Pro accounts yet.")
        for r in rows:
            when = datetime.fromtimestamp(r["updated_at"], timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            mail = (store.account_of(r["address"]) or {}).get("email")
            print(f"{r['address']}{f' ({mail})' if mail else ''}  {r['plan']:<7}  {when}  {r['note'] or ''}")
        return 0

    try:
        if "@" in args.address:
            account = store.email_account(normalize_email(args.address))
            if not account:
                raise ValueError("no account with this email yet; its owner must sign in once first")
            address = account["wallet"] or account["id"]
        else:
            address = normalize_address(args.address)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.cmd == "show":
        print(f"{address}  {store.plan(address)}")
        return 0
    store.set_plan(address, args.cmd, getattr(args, "note", None))
    print(f"{address} is now {store.plan(address)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
