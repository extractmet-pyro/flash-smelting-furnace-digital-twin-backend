"""Generate the SYNTHETIC hourly ML demo dataset (seeded, reproducible).

Usage:  python -m scripts.generate_demo_ml_dataset [--hours 1200] [--seed 11]
Writes app/data/demo_ml_dataset_SYNTHETIC.csv and prints its SHA-256.
"""
import argparse
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from app.ml.datasets import generate, data_hash  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=1200)
    ap.add_argument("--seed", type=int, default=11)
    a = ap.parse_args()
    t = time.time()
    df = generate(a.hours, a.seed, progress=lambda f: print(f"  {100*f:5.1f} %", flush=True))
    out = pathlib.Path(__file__).resolve().parents[1] / "app" / "data" / "demo_ml_dataset_SYNTHETIC.csv"
    df.to_csv(out, index=False, float_format="%.6g")
    print(f"rows={len(df)} sha256={data_hash(df)} file={out} time={time.time()-t:.1f}s")
