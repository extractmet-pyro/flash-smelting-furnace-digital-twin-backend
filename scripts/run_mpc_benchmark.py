"""Closed-loop benchmark (simulation only): open loop vs PI baseline vs MPC.
Usage: python -m scripts.run_mpc_benchmark [--hours 4] [--scenario blend_change]
Writes docs/benchmark_results.json."""
import argparse, json, os, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/fsf_bench.db")
from app.db.models import Base  # noqa
from app.db.session import engine  # noqa
Base.metadata.create_all(engine())
from app.control.benchmark import benchmark  # noqa

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=4.0)
    ap.add_argument("--scenario", default="blend_change")
    a = ap.parse_args()
    r = benchmark(a.hours, a.scenario, progress=lambda f: print(f"{100*f:5.1f}%", flush=True))
    out = pathlib.Path(__file__).resolve().parents[1] / "docs" / "benchmark_results.json"
    out.write_text(json.dumps(r, indent=1, default=float))
    for k, v in r["results"].items():
        print(k, {kk: (round(vv, 3) if isinstance(vv, float) else vv) for kk, vv in v["metrics"].items()})
