import os, sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "apps/api"), str(ROOT / "apps/worker")]
STATE = ROOT / "tests/.state"
STATE.mkdir(exist_ok=True)
os.environ["DATABASE_URL"] = "sqlite:///" + str(STATE / f"test-{os.getpid()}.db")
from fastapi.testclient import TestClient
from alpha.main import app, limits
from alpha.store import initialize


@pytest.fixture(scope="session", autouse=True)
def database_schema():
    initialize()


@pytest.fixture
def client():
    limits.clear()
    with TestClient(app) as c:
        yield c


@pytest.fixture
def authenticated(client):
    response = client.post("/api/v1/auth/demo")
    assert response.status_code == 200
    return client
