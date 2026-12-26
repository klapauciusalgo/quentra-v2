"""Delivers notifications to subscribed devices.

Listens to the live engine (algo signals) and the execution log (testnet and
live orders). Nothing here can slow down or break trading: listeners only build a
small message and queue it; delivery runs in separate tasks. Demo signals and
events older than ``STALE_AFTER_S`` never notify.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import OrderedDict
from typing import Callable, Optional

import httpx

import push_messages
from executor import STALE_AFTER_S, _event_age_s
from push_store import PushStore
from webpush import Vapid, check_endpoint, encrypt

logger = logging.getLogger("quentra_push")

RETRY_DELAYS_S = (2, 10, 45)
STOP_WAIT_S = 4            # an entry waits this long for its stop so both fit in one message
REPEAT_WINDOW_S = 6 * 3600  # the same warning is pushed at most once in this window
ERROR_REPEAT_WINDOW_S = 3600
TTL_S = {"entry": 3 * 3600, "exit": 12 * 3600, "protect": 3 * 3600}  # default 24 h
MAX_QUEUE = 1000


def _default_name(strategy_id: str) -> str:
    from executor import _algo_name
    return _algo_name(strategy_id, {})


class PushService:
    def __init__(self, store: PushStore, vapid: Vapid, *, transport: Optional[httpx.AsyncBaseTransport] = None,
                 algo_name: Callable[[str], str] = _default_name, contact: Optional[str] = None,
                 clock: Callable[[], float] = time.time, retry_delays=RETRY_DELAYS_S, stop_wait: float = STOP_WAIT_S):
        self.store, self.vapid = store, vapid
        self.algo_name = algo_name
        self._transport, self._contact, self._clock = transport, contact, clock
        self._retry_delays, self._stop_wait = retry_delays, stop_wait
        self._client: Optional[httpx.AsyncClient] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._tasks: set[asyncio.Task] = set()
        self._slots = asyncio.Semaphore(10)
        self._seen: "OrderedDict[tuple, float]" = OrderedDict()
        self._waiting: dict[tuple, tuple] = {}  # entries waiting for their stop

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self._loop = asyncio.get_running_loop()

    async def stop(self) -> None:
        self._loop = None
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._client:
            await self._client.aclose()
            self._client = None

    async def drain(self) -> None:
        """Test hook: wait until every queued delivery finished."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    def _spawn(self, coro) -> None:
        if len(self._tasks) >= MAX_QUEUE:
            coro.close()
            logger.warning("Push queue is full, notification dropped")
            return
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._done)

    def _done(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception():
            logger.error("Push task failed: %r", task.exception())

    def _first_time(self, key: tuple, window: float = 24 * 3600) -> bool:
        now = self._clock()
        if now - self._seen.get(key, float("-inf")) < window:
            return False
        self._seen[key] = now
        self._seen.move_to_end(key)
        while len(self._seen) > 5000:
            self._seen.popitem(last=False)
        return True

    # -------------------------------------------------------------- sources
    async def on_signal(self, event: dict) -> None:
        """binance_manager listener."""
        if not isinstance(event, dict) or event.get("type") not in (
                "NEW_SIGNAL", "SIGNAL_EXIT", "BREAKEVEN_LOCKED", "PARTIAL_TAKE_PROFIT"):
            return
        age = _event_age_s(event, self._clock())
        if age is not None and age > STALE_AFTER_S:
            return
        msg = push_messages.signal_message(event)
        if msg and self._first_time((msg["key"],)):
            self._spawn(self._broadcast(msg))

    def on_order(self, row: dict) -> None:
        """Execution-log listener. May be called from a worker thread."""
        if row.get("action") not in push_messages.ORDER_ACTIONS or self._loop is None:
            return
        self._loop.call_soon_threadsafe(self._order, dict(row))

    def _order(self, row: dict) -> None:
        slot = (row["address"], row["network"], row.get("strategy_id"), row.get("coin"))
        waiting = self._waiting.pop(slot, None)
        if waiting:  # the next line of the same trade: its stop, or why there is none
            opened, timer = waiting
            timer.cancel()
            placed = row["action"] == "stop"
            self._send_order(opened, (row.get("data") or {}).get("trigger_px") if placed else None)
            if placed:
                return
        if row["action"] == "open":
            def flush():
                self._waiting.pop(slot, None)
                self._send_order(row, None)
            self._waiting[slot] = (row, asyncio.get_running_loop().call_later(self._stop_wait, flush))
            return
        self._send_order(row, None)

    def _send_order(self, row: dict, stop: Optional[float]) -> None:
        msg = push_messages.order_message(row, self.algo_name, stop)
        if not msg:
            return
        if row["action"] in ("skip", "error"):
            # A missing agent wallet fails every algo the same way: say it once, not all day.
            detail = str(row.get("detail") or "")
            algo = () if detail.startswith("No active agent") else (row.get("strategy_id"), row.get("coin"))
            window = REPEAT_WINDOW_S if row["action"] == "skip" else ERROR_REPEAT_WINDOW_S
            if not self._first_time((row["address"], row["network"], detail, *algo), window):
                return
        self._spawn(self._to_wallet(row["address"], msg))

    def check_altseason(self, state: str, date: str) -> None:
        """Notify when the rule state differs from the last one seen (the first run only records it)."""
        last = self.store.meta("altseason_state")
        if state == last or state not in push_messages.ALTSEASON:
            return
        self.store.set_meta("altseason_state", state)
        if last is not None:
            self._spawn(self._broadcast(push_messages.altseason_message(state, date)))

    # ------------------------------------------------------------- delivery
    async def _broadcast(self, msg: dict) -> None:
        by_wallet: dict[str, list[dict]] = {}
        for device in self.store.devices():
            by_wallet.setdefault(device["address"], []).append(device)
        for address, devices in by_wallet.items():
            self._to_devices(address, devices, msg)

    async def _to_wallet(self, address: str, msg: dict) -> None:
        self._to_devices(address, self.store.devices(address), msg)

    def _to_devices(self, address: str, devices: list[dict], msg: dict) -> None:
        if not devices:
            return
        prefs = self.store.prefs(address)
        # Muting an algo silences its signals. Orders on the account always follow the order switch.
        if not prefs.get(msg["kind"]) or (msg["kind"] != "automation" and msg.get("algo") in prefs["muted"]):
            return
        for device in devices:
            self._spawn(self.deliver(device, msg))

    async def deliver(self, device: dict, msg: dict, retry: bool = True) -> tuple[bool, str]:
        """Send one message to one device, with retries. Returns (accepted, problem);
        the device is deleted when its push service says it no longer exists."""
        payload = {k: msg.get(k) for k in ("kind", "tone", "title", "body", "url", "ts", "network")}
        payload["tag"] = msg["key"]
        urgent = msg["kind"] != "altseason"
        try:
            endpoint = check_endpoint(device["endpoint"])
            body = encrypt(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode(), device["p256dh"], device["auth"])
        except ValueError as exc:
            self.store.failed(device["id"], gone=True)
            return False, str(exc)
        problem = "The push service did not answer"
        for delay in (*(self._retry_delays if retry else ()), None):
            wait = delay
            try:
                async with self._slots:
                    res = await self._http().post(endpoint, content=body, headers={
                        "Authorization": self.vapid.authorization(endpoint, self._contact or device["origin"]),
                        "Content-Type": "application/octet-stream", "Content-Encoding": "aes128gcm",
                        "TTL": str(TTL_S.get(msg["kind"], 24 * 3600)), "Urgency": "high" if urgent else "normal"})
            except httpx.HTTPError as exc:
                logger.warning("Push delivery failed: %s", exc.__class__.__name__)
            else:
                if res.status_code in (200, 201, 202, 204):
                    self.store.delivered(device["id"])
                    return True, ""
                if res.status_code in (404, 410):
                    self.store.failed(device["id"], gone=True)
                    return False, "This device is no longer subscribed. Turn notifications on again."
                problem = f"The push service refused the message (HTTP {res.status_code})"
                logger.warning("Push refused by %s: HTTP %s %s", httpx.URL(endpoint).host, res.status_code, res.text[:200])
                if res.status_code != 429 and res.status_code < 500:
                    break
                after = res.headers.get("retry-after", "")
                if delay is not None and after.isdigit():
                    wait = max(delay, min(int(after), 120))
            if wait is not None:
                await asyncio.sleep(wait)
        self.store.failed(device["id"])
        return False, problem

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=10.0, transport=self._transport, follow_redirects=False,
                                             headers={"User-Agent": "webpush"})
        return self._client
