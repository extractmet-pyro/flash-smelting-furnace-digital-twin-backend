"""Steady-state target selection (attainable vs operator targets).

Two levels: (1) the fast linear target optimiser used every MPC cycle
(AdvisoryMPC.steady_targets: steady gain of the non-integrating states, MV
bounds); (2) the nonlinear inverse of the first-principles model
(app.physics.steady_state.solve_inverse) for engineering studies."""
from app.physics.steady_state import solve_inverse  # noqa: F401
from app.control.mpc import AdvisoryMPC  # noqa: F401
