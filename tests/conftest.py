import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "vendor" / "hmkit" / "tools"))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT))

import fake_web  # noqa: E402
import hmc  # noqa: E402
from hmnews import runtime  # noqa: E402

hmc.install_env()   # the environment HMC sets on the pod: create_app() reads its keys from it
from hmnews.main import create_app  # noqa: E402

AUD, JWKS = hmc.AUD, hmc.JWKS
PEOPLE = ("anna", "ben")   # the subs the suite signs in as: members, each keyed by handle
ADMIN = "boss"             # an admin
LEVELS = {ADMIN: "admin", "stranger": None, "hmc": None}   # the rest are members; None: no hmnews entry


def token(sub: str, level: str | None = "", **kw) -> str:
    return hmc.token(sub, LEVELS.get(sub, "user") if level == "" else level, **kw)


def auth(sub: str, level: str | None = "") -> dict:
    """Bearer header for an HMC person: boss is an admin, `stranger` has no hmnews entry, `hmc` is the
    governor, anyone else is a member (HMC's `apps` claim, spec.md §3)."""
    return {"Authorization": "Bearer " + token(sub, level)}


def hold(values: dict | None = None) -> None:
    """What HMC holds, added to the copy the app reads (hmnews/runtime.py). Replaces the PUT of
    `admin.config` that 0.x tests made; a later call for the same key replaces its value."""
    if runtime.STATE is None:
        runtime.use({})
    runtime.STATE.settings.update(values or {})


@pytest.fixture(autouse=True)
def _hmcs_copy():
    """Every test starts with an empty copy from HMC (every value at its default) and leaves none."""
    runtime.reset()
    hold()
    yield
    runtime.reset()


@pytest.fixture
def web():
    """The invented web the suite reads (tests/fake_web.py); a test adds pages to it."""
    return fake_web.Web()


@pytest.fixture
def client(tmp_path, web):
    """The app as a LAN peer sees it (10.0.0.5): the dashboard feed's gate admits it."""
    app = create_app(tmp_path, JWKS, AUD, fetcher=web.fetcher)
    with TestClient(app, client=("10.0.0.5", 50000)) as c:
        c.conn = app.state.conn
        c.web = web
        yield c


@pytest.fixture
def mounted(tmp_path, web):
    app = create_app(tmp_path, JWKS, AUD, base_path="/hmnews", fetcher=web.fetcher)
    with TestClient(app, client=("10.0.0.5", 50000)) as c:
        c.conn = app.state.conn
        yield c
