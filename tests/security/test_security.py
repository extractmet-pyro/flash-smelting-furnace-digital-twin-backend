import importlib
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_write_endpoints_require_auth(client):
    assert client.post("/api/v1/simulations", json={}).status_code in (401, 403)
    assert client.put("/api/v1/mpc/config", json={}).status_code in (401, 403)
    assert client.post("/api/v1/ml/train", json={}).status_code in (401, 403)


def test_bad_token_rejected(client):
    r = client.post("/api/v1/simulations", json={}, headers={"Authorization": "Bearer abc.def"})
    assert r.status_code == 401


def test_role_enforced(client, h_view, h_op):
    assert client.post("/api/v1/simulations", json={}, headers=h_view).status_code == 403
    assert client.get("/api/v1/audit", headers=h_op).status_code == 403


def test_cors_allowlist(client):
    r = client.options("/api/v1/health", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert r.headers.get("access-control-allow-origin") != "https://evil.example"
    r2 = client.options("/api/v1/health", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    assert r2.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_request_size_limit(client):
    big = "x" * (6 * 1024 * 1024)
    r = client.post("/api/v1/steady-state/solve", content=big, headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_no_plant_write_path_in_code():
    """No adapter or route exposes a write/actuation to an external plant system."""
    src = "\n".join(p.read_text() for p in (ROOT / "app").rglob("*.py"))
    assert not re.search(r"def\s+write_(tag|value|setpoint)", src)
    from app.adapters.historian import HistorianAdapter
    assert HistorianAdapter.read_only
    assert not any(n.startswith("write") for n in dir(HistorianAdapter))


def test_opcua_adapter_refuses_writes():
    from app.adapters.opcua_readonly import OpcUaReadOnly

    class C:
        def read_value(self, node):
            return 1.0, "good", "t"
    a = OpcUaReadOnly("opc.tcp://x", {"T": "ns=2;s=T"}, client=C())
    assert a.read(["T"])[0]["value"] == 1.0
    try:
        a.write_value("T", 1)
        assert False
    except PermissionError:
        pass


def test_no_secrets_committed():
    for p in ROOT.rglob("*"):
        if p.is_file() and p.suffix in (".py", ".yaml", ".yml", ".toml", ".ini", ".md") and ".venv" not in str(p):
            t = p.read_text(errors="ignore")
            assert not re.search(r"-----BEGIN (RSA|EC|OPENSSH) PRIVATE KEY", t)


def test_production_requires_secret(monkeypatch):
    from app import config
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("AUTH_MODE", "login")
    monkeypatch.delenv("SECRET_KEY", raising=False)
    try:
        config.Settings()
        assert False, "should refuse"
    except RuntimeError:
        pass
