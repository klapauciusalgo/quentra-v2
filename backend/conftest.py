"""Keep the test suite from writing into the real backend/runtime overlay.

The live engine derives its runtime directory (catalogs and the closed-candle
cursor) from ``live_signal_engine.__file__``. Several tests already redirect
that path themselves; this session default covers every other test, which
previously mutated the catalogs served by a running local backend.
"""

import shutil
from pathlib import Path

import pytest


@pytest.fixture(autouse=True, scope="session")
def _isolate_engine_runtime(tmp_path_factory):
    import live_signal_engine as lse

    backend_dir = Path(__file__).resolve().parent
    root = tmp_path_factory.mktemp("engine-runtime-root")
    data_dir = root / "backend" / "data"
    data_dir.mkdir(parents=True)
    for name in ("strategies.json", "strategies_eth.json"):
        shutil.copy(backend_dir / "data" / name, data_dir / name)

    patcher = pytest.MonkeyPatch()
    patcher.setattr(lse, "__file__", str(root / "backend" / "live_signal_engine.py"))
    yield root
    patcher.undo()


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    """Every test starts with empty rate-limit windows."""
    import security

    security.limiter.reset()
    yield
