"""GET /api/strategies: overlapping requests share one build, per access level."""
import asyncio
import threading
from types import SimpleNamespace

import pytest

import main


@pytest.fixture
def slow_build(monkeypatch):
    calls, release = [], threading.Event()

    def build(catalog, sym, is_pro, rules):
        calls.append((sym, is_pro, rules))
        release.wait(5)
        if sym == "ETHUSDT":
            raise RuntimeError("broken catalog")
        return f"{sym}-{is_pro}-{rules}".encode()

    async def access(request):
        return request.pro

    monkeypatch.setattr(main, "_strategy_list_json", build)
    monkeypatch.setattr(main, "request_has_pro_access", access)
    monkeypatch.setattr(main, "request_can_view_rules", access)
    main._STRATEGY_LIST_BUILDS.clear()
    return calls, release


FREE, PRO = SimpleNamespace(pro=False), SimpleNamespace(pro=True)


def test_overlapping_requests_share_a_build_but_never_across_access_levels(slow_build):
    calls, release = slow_build

    async def run():
        tasks = [asyncio.create_task(main.list_strategies(r, "BTCUSDT")) for r in (FREE, FREE, PRO, FREE)]
        await asyncio.sleep(0.1)
        tasks[0].cancel()  # the first client leaves
        await asyncio.sleep(0)
        release.set()
        return await asyncio.gather(*tasks, return_exceptions=True)

    first, second, pro, last = asyncio.run(run())
    assert isinstance(first, asyncio.CancelledError)
    assert second.body == last.body == b"BTCUSDT-False-False"
    assert pro.body == b"BTCUSDT-True-True"
    assert sorted(calls) == [("BTCUSDT", False, False), ("BTCUSDT", True, True)]


def test_a_finished_or_failed_build_is_not_reused(slow_build):
    calls, release = slow_build
    release.set()

    async def run():
        await main.list_strategies(FREE, "BTCUSDT")
        await asyncio.sleep(0)
        await main.list_strategies(FREE, "BTCUSDT")
        for _ in range(2):
            with pytest.raises(RuntimeError):
                await main.list_strategies(FREE, "ETHUSDT")
            await asyncio.sleep(0)

    asyncio.run(run())
    assert len(calls) == 4
    assert not main._STRATEGY_LIST_BUILDS


@pytest.mark.parametrize("value, expected", [
    ("2026-12-28 07:00:00 UTC", 1798441200), ("2026-12-28 07:00:00", 1798441200), ("2026-12-28T14:00:00+07:00", 1798441200),
    (" 1798441200 ", 1798441200), ("1798441200000", 1798441200), (1798441200, 1798441200), (1798441200000.0, 1798441200),
    ("", None), ("RUNNING", None), (None, None), (float("nan"), None),
])
def test_event_times(value, expected):
    assert main._normalize_event_timestamp(value) == expected
    assert main._normalize_event_timestamp(value) == expected  # from the cache
