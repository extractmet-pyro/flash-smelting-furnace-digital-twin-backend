import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
_tmp = tempfile.mkdtemp(prefix="fsf-test-")
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_tmp}/test.db")
os.environ.setdefault("MODEL_REGISTRY_DIR", f"{_tmp}/registry")
os.environ.setdefault("BOOTSTRAP_ML", "false")
os.environ.setdefault("SECRET_KEY", "test-secret-key-not-for-production")
os.environ.setdefault("RATE_LIMIT_PER_MIN", "100000")
os.environ["AUTH_MODE"] = "login"  # role tests need login mode; open mode tested in test_open_mode.py

import pytest  # noqa: E402


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c


def _token(client, user):
    r = client.post("/api/v1/auth/login", json={"username": user, "password": f"{user}-demo"})
    return {"Authorization": "Bearer " + r.json()["access_token"]}


@pytest.fixture(scope="session")
def h_op(client):
    return _token(client, "operator")


@pytest.fixture(scope="session")
def h_eng(client):
    return _token(client, "engineer")


@pytest.fixture(scope="session")
def h_view(client):
    return _token(client, "viewer")


@pytest.fixture(scope="session")
def base_result():
    from app.physics.steady_state import SteadyInput, solve_forward
    return solve_forward(SteadyInput())
