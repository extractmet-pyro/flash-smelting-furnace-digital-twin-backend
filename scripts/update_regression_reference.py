"""Regenerate tests/regression/reference_base_case.json (deliberate model change only)."""
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from app.physics.steady_state import SteadyInput, solve_forward  # noqa
from tests.regression.test_regression import KEYS  # noqa
r = solve_forward(SteadyInput())
out = pathlib.Path(__file__).resolve().parents[1] / "tests" / "regression" / "reference_base_case.json"
out.write_text(json.dumps({k: r["kpis"][k] for k in KEYS}, indent=1))
print(out.read_text())
