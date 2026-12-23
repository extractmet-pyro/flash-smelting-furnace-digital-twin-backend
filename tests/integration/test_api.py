import io
import time


def test_health_meta(client):
    assert client.get("/api/v1/health").json()["status"] == "ok"
    m = client.get("/api/v1/meta").json()
    assert m["reaction_validation"]["all_balanced"] and m["advisory_only"]


def test_steady_solve_and_error_format(client):
    r = client.post("/api/v1/steady-state/solve", json={})
    assert r.status_code == 200 and r.json()["balances"]["status"] == "accepted"
    bad = client.post("/api/v1/steady-state/solve", json={"blend_lots": [{"lot_id": "CONC-A", "fraction": 0.5}]})
    assert bad.status_code == 422
    e = bad.json()["error"]
    assert e["code"] == "VALIDATION" and e["request_id"]


def test_unknown_lot_404(client):
    r = client.post("/api/v1/steady-state/solve", json={"blend_lots": [{"lot_id": "NOPE", "fraction": 1.0}]})
    assert r.status_code == 404


def test_sweep_and_tornado(client):
    r = client.post("/api/v1/steady-state/sensitivity", json={"variable": "flux_tph", "values": [10, 12, 14]})
    assert r.status_code == 200 and len(r.json()["rows"]) == 3


def test_materials_crud_requires_engineer(client, h_op, h_eng):
    lot = {"id": "CONC-T1", "kind": "concentrate", "assay_wt_pct": {"Cu": 27, "Fe": 29, "S": 32, "SiO2": 8,
                                                                       "Al2O3": 2, "CaO": 1, "MgO": 1}}
    assert client.post("/api/v1/materials", json=lot, headers=h_op).status_code == 403
    r = client.post("/api/v1/materials", json=lot, headers=h_eng)
    assert r.status_code == 200 and r.json()["version"] >= 1
    r2 = client.post("/api/v1/steady-state/solve", json={"blend_lots": [{"lot_id": "CONC-T1", "fraction": 1.0}]})
    assert r2.status_code == 200


def test_blend_optimizer(client):
    r = client.post("/api/v1/blend/optimize", json={}).json()
    assert r["feasible"] and abs(sum(r["fractions"].values()) - 1) < 1e-9


def test_simulation_lifecycle_and_stream(client, h_op, h_view):
    s = client.post("/api/v1/simulations", json={"scenario": "baseline", "mpc_enabled": False}, headers=h_op).json()
    sid = s["id"]
    r = client.post(f"/api/v1/simulations/{sid}/step", json={"n": 5}, headers=h_op)
    assert r.status_code == 200 and len(r.json()["records"]) == 5
    assert client.post(f"/api/v1/simulations/{sid}/inputs", json={"changes": {"flux_tph": 13.0}},
                       headers=h_op).status_code == 200
    assert client.post(f"/api/v1/simulations/{sid}/inputs", json={"changes": {"flux_tph": 999}},
                       headers=h_op).status_code == 422
    h = client.get(f"/api/v1/simulations/{sid}/history?since_seq=2").json()
    assert [x["seq"] for x in h["records"]] == [3, 4, 5]
    tok = client.post("/api/v1/auth/stream-token", headers=h_view).json()["stream_token"]
    with client.stream("GET", f"/api/v1/stream/{sid}?stream_token={tok}&last_event_id=3&max_seconds=2") as resp:
        assert resp.status_code == 200
        buf = "".join(resp.iter_text())
        assert "id: 4" in buf and "id: 3\n" not in buf
    est = client.get(f"/api/v1/estimation/{sid}").json()
    assert "states" in est["summary"]
    assert client.get(f"/api/v1/simulations/{sid}/export.csv").text.startswith("# SIMULATED DATA")


def test_mpc_recommend_and_decision(client, h_op):
    sid = client.post("/api/v1/simulations", json={}, headers=h_op).json()["id"]
    client.post(f"/api/v1/simulations/{sid}/step", json={"n": 2}, headers=h_op)
    rec = client.post("/api/v1/mpc/recommend", json={"session_id": sid}).json()
    assert rec["advisory_only"]
    if rec["status"] == "recommendation":
        d = client.post(f"/api/v1/mpc/{sid}/decision", json={"recommendation_id": rec["id"], "decision": "accept"},
                        headers=h_op).json()
        assert "SIMULATION ONLY" in d["note"]
        stale = client.post(f"/api/v1/mpc/{sid}/decision", json={"recommendation_id": "old-id", "decision": "accept"},
                            headers=h_op)
        assert stale.status_code == 409


def test_data_import_validation(client, h_eng):
    csv = "timestamp,FSF.O2.FLOW_NM3H,FSF.UPTAKE.T_EXIT_C\nUTC,Nm3/h,K\n2026-01-01T00:00:00Z,14000,1200\n"
    r = client.post("/api/v1/data/import", files={"file": ("p.csv", io.BytesIO(csv.encode()), "text/csv")},
                    headers=h_eng).json()
    assert not r["ok"] and any("unit" in m["msg"] for m in r["messages"])
    tpl = client.get("/api/v1/data/templates/process_data.csv").text
    r2 = client.post("/api/v1/data/import", files={"file": ("p.csv", io.BytesIO(tpl.encode()), "text/csv")},
                     headers=h_eng).json()
    assert r2["ok"], r2["messages"]
    x = client.get("/api/v1/data/templates/process_data.xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"


def test_ml_train_job_and_predict(client, h_eng):
    jid = client.post("/api/v1/ml/train", json={"targets": ["slag_Fe3O4_lab"]}, headers=h_eng).json()["job_id"]
    for _ in range(120):
        j = client.get(f"/api/v1/jobs/{jid}").json()
        if j["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.5)
    assert j["status"] == "succeeded", j
    models = client.get("/api/v1/ml/models").json()
    mid = models[-1]["model_id"]
    assert client.post(f"/api/v1/ml/models/{mid}/status", json={"status": "approved"}, headers=h_eng).status_code == 200
    p = client.post("/api/v1/ml/predict", json={"target": "slag_Fe3O4_lab", "features": {}, "physics_prediction": 8.0}).json()
    assert p["source"].startswith("physics-only")  # missing features -> gate fallback


def test_audit_trail(client, h_eng):
    rows = client.get("/api/v1/audit", headers=h_eng).json()
    assert any(r["action"] == "login" for r in rows)


def test_literature_register_endpoint(client):
    r = client.get("/api/v1/calibration/literature")
    assert r.status_code == 200
    d = r.json()
    assert d["release"] == "1.1.0" and len(d["rows"]) >= 20
    assert any(x["status"] == "site" for x in d["rows"])
