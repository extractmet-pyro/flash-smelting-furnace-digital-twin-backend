"""Linear time-varying MPC (advisory) on the reduced physics model.

Cycle (executed by advise()):
  validate data age/quality -> use current estimator state -> linearise ->
  steady-state target selection (attainable vs operator targets) -> build
  condensed QP (move blocking) -> solve with OSQP (SciPy SLSQP fallback) within
  the time budget -> validate the candidate on the nonlinear reduced model ->
  publish ONLY the first move with predictions, active constraints, slacks,
  objective breakdown and reason codes. No actuation path exists.

QP:  min  sum_k ||(y_k - r)/sc||^2_Q + ||dU/sc||^2_R + ||(u_k - u_ref)/sc||^2_S
         + w_econ * c'u_k / (|c'u0|+1) + rho2 ||s||^2 + rho1 1's + terminal
     s.t. MV absolute and rate bounds, enrichment window (linear in O2/air),
          hard CV limits (never softened), soft CV limits with slack s >= 0.
"""
from __future__ import annotations

import math
import time
import uuid
from typing import Dict, List, Optional

import numpy as np
import scipy.sparse as sp

from app.control.constraints import MPCConfig, validate_config
from app.control.economic import cost_vector, breakdown
from app.control.fallback import REASONS
from app.control.linearization import linearize
from app.physics.reduced import ReducedModel, U_NAMES, Y_NAMES, X_NAMES
from app.domain import units as U

try:
    import osqp
    HAVE_OSQP = True
except Exception:  # pragma: no cover
    HAVE_OSQP = False

YI = {n: i for i, n in enumerate(Y_NAMES)}
UI = {n: i for i, n in enumerate(U_NAMES)}


def _blocks(Np, Nc):
    L = int(math.ceil(Np / Nc))
    starts = [min(b * L, Np - 1) for b in range(Nc)]
    return starts, L


def predict_matrices(J, Np, Nc, u_prev, d=None):
    """Y = F + G dU (stacked k=1..Np, each y of length ny); also U_k = u_prev + M_k dU."""
    A, B, C, D, c, e = J["A"], J["B"], J["C"], J["D"], J["c"], J["e"]
    nx, nu, ny = A.shape[0], B.shape[1], C.shape[0]
    starts, L = _blocks(Np, Nc)
    nz = Nc * nu
    M = np.zeros((Np, nu, nz))
    for k in range(Np):
        for b, s in enumerate(starts):
            if k >= s:
                M[k, :, b * nu:(b + 1) * nu] = np.eye(nu)
    x_free = J["x0"].copy()
    Xg = np.zeros((nx, nz))
    F = np.zeros((Np, ny))
    G = np.zeros((Np, ny, nz))
    for k in range(Np):
        uk_free = u_prev
        x_free = A @ x_free + B @ uk_free + c
        Xg = A @ Xg + B @ M[k]
        F[k] = C @ x_free + D @ uk_free + e
        G[k] = C @ Xg + D @ M[k]
    return F, G, M, starts, L


class AdvisoryMPC:
    def __init__(self, model: ReducedModel, cfg: Optional[MPCConfig] = None):
        self.m = model
        self.cfg = cfg or MPCConfig()
        self._J = None
        self._k = 0
        self.last_valid = None
        self.log: List[dict] = []

    # ---------------------------------------------------- target optimiser
    def steady_targets(self, J, u0) -> dict:
        """Attainable steady targets from the linearised steady gain on the
        non-integrating states (inventories excluded)."""
        cfg = self.cfg
        A, B, C, D = J["A"], J["B"], J["C"], J["D"]
        keep = [1, 3, 4, 5]  # grade, Fe3O4, SiO2, T (mixing/thermal states have |A_ii|<1)
        Ak = A[np.ix_(keep, keep)]
        Bk = B[keep, :]
        try:
            Kss = C[:, keep] @ np.linalg.solve(np.eye(len(keep)) - Ak, Bk) + D
        except np.linalg.LinAlgError:
            Kss = D
        en = [m for m in cfg.mvs if m["enabled"]]
        idx = [UI[m["name"]] for m in en]
        y0 = J["h0"]
        rows, rhs = [], []
        tgt = {}
        for cv in cfg.cvs:
            if cv["kind"] == "soft" and cv.get("target") is not None and cv["Q"] > 0:
                w = math.sqrt(cv["Q"]) / cv["scale"]
                rows.append(w * Kss[YI[cv["name"]], idx])
                rhs.append(w * (cv["target"] - y0[YI[cv["name"]]]))
                tgt[cv["name"]] = cv["target"]
        if not rows:
            return dict(u_s=u0.copy(), attainable={}, operator=tgt)
        Mx = np.vstack(rows + [np.diag([m.get("ss_weight", 0.02) / m["scale"] for m in en])])
        r = np.concatenate([np.array(rhs), np.zeros(len(en))])
        lo = np.array([m["lo"] - u0[UI[m["name"]]] for m in en])
        hi = np.array([m["hi"] - u0[UI[m["name"]]] for m in en])
        from scipy.optimize import lsq_linear
        sol = lsq_linear(Mx, r, bounds=(lo, hi))
        u_s = u0.copy()
        u_s[idx] += sol.x
        y_s = y0 + Kss @ (u_s - u0)
        att = {n: float(y_s[YI[n]]) for n in tgt}
        return dict(u_s=u_s, attainable=att, operator=tgt, steady_gain_rank=int(np.linalg.matrix_rank(Kss[:, idx])),
                    note="operator targets projected onto attainable set (linear steady gain, MV bounds)")

    # ------------------------------------------------------------- advise
    def advise(self, x_hat, u_prev, d, data_age_s=0.0, estimator_ok=True, y_meas: Optional[Dict[str, float]] = None,
               P_x: Optional[np.ndarray] = None, mode: str = "advisory") -> dict:
        cfg = self.cfg
        t0 = time.perf_counter()
        rec = dict(id=str(uuid.uuid4()), created_wall_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                   ttl_s=cfg.recommendation_ttl_s, model_version="reduced-ltv-1", config_hash=cfg.hash(),
                   status="no_recommendation", reason_codes=[], advisory_only=True)
        errs = [m for m in validate_config(cfg) if m["level"] == "error"]
        if errs:
            rec["reason_codes"].append("SOLVER_FAILURE"); rec["config_errors"] = errs
            return self._finish(rec, t0)
        if mode not in ("advisory", "simulation", "shadow"):
            rec["reason_codes"].append("MODE_BLOCKED"); return self._finish(rec, t0)
        if data_age_s > cfg.max_data_age_s:
            rec["reason_codes"].append("STALE_DATA"); return self._finish(rec, t0)
        if not estimator_ok:
            rec["reason_codes"].append("ESTIMATOR_UNHEALTHY"); return self._finish(rec, t0)
        x_hat = np.asarray(x_hat, float); u_prev = np.asarray(u_prev, float); d = np.asarray(d, float)
        if not (1300 < x_hat[5] < 1800 and 0.3 < x_hat[1] < 0.8):
            rec["reason_codes"].append("EXTRAPOLATION"); return self._finish(rec, t0)
        try:
            if self._J is None or self._k % cfg.relinearize_every == 0:
                self._J = linearize(self.m, x_hat, u_prev, d, cfg.dt_s)
            else:  # re-anchor affine terms at the current point
                J = self._J
                f0 = self.m.f(x_hat, u_prev, d, cfg.dt_s)
                h0 = self.m.h(x_hat, u_prev)
                J.update(x0=x_hat.copy(), u0=u_prev.copy(), f0=f0, h0=h0,
                         c=f0 - J["A"] @ x_hat - J["B"] @ u_prev, e=h0 - J["C"] @ x_hat - J["D"] @ u_prev)
            self._k += 1
        except Exception as exc:
            rec["reason_codes"].append("SOLVER_FAILURE"); rec["error"] = str(exc)
            return self._finish(rec, t0)
        J = dict(self._J)
        # offset-free: output bias for continuously measured CVs
        bias = np.zeros(len(Y_NAMES))
        for k, v in (y_meas or {}).items():
            if k in YI and v is not None and np.isfinite(v):
                bias[YI[k]] = v - J["h0"][YI[k]]
        J["e"] = J["e"] + bias
        tg = self.steady_targets(J, u_prev)
        Np, Nc = cfg.prediction_horizon, cfg.control_moves
        F, G, M, starts, L = predict_matrices(J, Np, Nc, u_prev)
        nu = len(U_NAMES)
        en = {m["name"]: m for m in cfg.mvs}
        enabled = np.array([en.get(n, {"enabled": False})["enabled"] for n in U_NAMES])
        sc_u = np.array([en.get(n, {"scale": 1.0})["scale"] for n in U_NAMES])
        nz_u = Nc * nu
        soft = [c for c in cfg.cvs if c["kind"] == "soft" and (c.get("lo") is not None or c.get("hi") is not None)]
        hard = [c for c in cfg.cvs if c["kind"] == "hard"]
        ns = 2 * len(soft)
        nz = nz_u + ns
        H = np.zeros((nz, nz)); q = np.zeros(nz)
        # tracking (+terminal)
        r_vec = {}
        for cv in cfg.cvs:
            if cv["kind"] != "soft" or cv.get("target") is None or cv["Q"] <= 0:
                continue
            j = YI[cv["name"]]
            r = tg["attainable"].get(cv["name"], cv["target"])
            r_vec[cv["name"]] = r
            for k in range(Np):
                w = cv["Q"] / cv["scale"] ** 2 * (cfg.terminal_weight if k == Np - 1 else 1.0)
                g = G[k, j, :]
                H[:nz_u, :nz_u] += 2 * w * np.outer(g, g)
                q[:nz_u] += 2 * w * (F[k, j] - r) * g
        # move suppression and reference
        for b in range(Nc):
            for i, n in enumerate(U_NAMES):
                zi = b * nu + i
                Rw = en.get(n, {"R": 1.0})["R"] / sc_u[i] ** 2
                H[zi, zi] += 2 * Rw * (Np / Nc)
        for k in range(Np):
            for i, n in enumerate(U_NAMES):
                S = en.get(n, {"S": 0.0}).get("S", 0.0) / sc_u[i] ** 2
                if S > 0:
                    mrow = M[k, i, :]
                    H[:nz_u, :nz_u] += 2 * S * np.outer(mrow, mrow)
                    q[:nz_u] += 2 * S * (u_prev[i] - tg["u_s"][i]) * mrow
        # economic (normalised)
        cvec = cost_vector(cfg.prices)
        econ_norm = abs(cvec @ u_prev) + 1.0
        if cfg.economic_weight > 0:
            for k in range(Np):
                q[:nz_u] += cfg.economic_weight / Np * (cvec @ M[k]) / econ_norm * 100.0
            cu = [c for c in cfg.cvs if c["kind"] == "economic" and c["name"] == "slag_Cu_wt"]
            if cu:
                slag_tph = 50.0
                for k in range(Np):
                    q[:nz_u] += (cfg.economic_weight / Np * slag_tph / 100 * cfg.prices["cu_in_slag_per_t"]
                                 * G[k, YI["slag_Cu_wt"], :] / econ_norm * 100.0)
        # slacks
        for s in range(ns):
            H[nz_u + s, nz_u + s] = 2 * cfg.slack_quadratic
            q[nz_u + s] = cfg.slack_linear
        H += 1e-8 * np.eye(nz)
        # constraints
        Arows, lo_c, hi_c, labels = [], [], [], []
        for b in range(Nc):
            for i, n in enumerate(U_NAMES):
                zi = b * nu + i
                row = np.zeros(nz); row[zi] = 1
                if not enabled[i]:
                    Arows.append(row); lo_c.append(0.0); hi_c.append(0.0); labels.append(f"{n}:frozen")
                else:
                    rt = en[n]["rate"] * (L if b > 0 else 1)
                    Arows.append(row); lo_c.append(-rt); hi_c.append(rt); labels.append(f"{n}:rate")
        for k in sorted(set(starts)):
            for i, n in enumerate(U_NAMES):
                if not enabled[i]:
                    continue
                row = np.zeros(nz); row[:nz_u] = M[k, i, :]
                Arows.append(row); lo_c.append(en[n]["lo"] - u_prev[i]); hi_c.append(en[n]["hi"] - u_prev[i])
                labels.append(f"{n}:bounds@{k}")
        io, ia = UI["oxygen_stream_Nm3h"], UI["air_stream_Nm3h"]
        pur = cfg.oxygen_purity
        for k in sorted(set(starts)):
            for lim, sign, lab in ((cfg.enrichment_max_pct / 100, 1, "max"), (cfg.enrichment_min_pct / 100, -1, "min")):
                # sign*(pur*O2 + 0.2095*air - lim*(O2+air)) <= 0
                co = sign * (pur - lim); ca = sign * (U.O2_IN_AIR_MOL_FRAC - lim)
                row = np.zeros(nz); row[:nz_u] = co * M[k, io, :] + ca * M[k, ia, :]
                const = co * u_prev[io] + ca * u_prev[ia]
                Arows.append(row); lo_c.append(-np.inf); hi_c.append(-const); labels.append(f"enrichment_{lab}@{k}")
        for cv in hard:
            j = YI[cv["name"]]
            for k in range(Np):
                row = np.zeros(nz); row[:nz_u] = G[k, j, :]
                lo_v = -np.inf if cv.get("lo") is None else cv["lo"] - F[k, j]
                # back-off keeps the plant inside the hard limit despite model-plant mismatch
                hi_v = np.inf if cv.get("hi") is None else cv["hi"] * (1.0 - cv.get("backoff_frac", 0.0)) - F[k, j]
                Arows.append(row); lo_c.append(lo_v); hi_c.append(hi_v); labels.append(f"{cv['name']}:hard@{k}")
        for si, cv in enumerate(soft):
            j = YI[cv["name"]]
            for k in range(0, Np, 3):
                if cv.get("lo") is not None:
                    row = np.zeros(nz); row[:nz_u] = G[k, j, :]; row[nz_u + 2 * si] = 1.0
                    Arows.append(row); lo_c.append(cv["lo"] - F[k, j]); hi_c.append(np.inf)
                    labels.append(f"{cv['name']}:soft_lo@{k}")
                if cv.get("hi") is not None:
                    row = np.zeros(nz); row[:nz_u] = G[k, j, :]; row[nz_u + 2 * si + 1] = -1.0
                    Arows.append(row); lo_c.append(-np.inf); hi_c.append(cv["hi"] - F[k, j])
                    labels.append(f"{cv['name']}:soft_hi@{k}")
        for s in range(ns):
            row = np.zeros(nz); row[nz_u + s] = 1.0
            Arows.append(row); lo_c.append(0.0); hi_c.append(np.inf); labels.append(f"slack{s}>=0")
        Acon = np.vstack(Arows); lo_c = np.array(lo_c, float); hi_c = np.array(hi_c, float)
        solver = "osqp"
        z = None
        status = "unknown"
        try:
            if not HAVE_OSQP:
                raise RuntimeError("osqp unavailable")
            prob = osqp.OSQP()
            BIG = 1e20
            prob.setup(P=sp.csc_matrix(np.triu(H)), q=q, A=sp.csc_matrix(Acon),
                       l=np.where(np.isfinite(lo_c), lo_c, -BIG), u=np.where(np.isfinite(hi_c), hi_c, BIG),
                       verbose=False, eps_abs=1e-7, eps_rel=1e-7, max_iter=50000, polish=True,
                       time_limit=cfg.time_budget_s)
            res = prob.solve()
            status = res.info.status
            if status in ("solved", "solved inaccurate"):
                z = res.x
            elif "infeasible" in status:
                rec["reason_codes"].append("INFEASIBLE")
            elif "time limit" in status:
                rec["reason_codes"].append("TIMEOUT")
            else:
                rec["reason_codes"].append("SOLVER_FAILURE")
        except Exception as exc:
            solver = "scipy-slsqp"
            from scipy.optimize import minimize
            fin_lo = np.isfinite(lo_c); fin_hi = np.isfinite(hi_c)
            cons = [{"type": "ineq", "fun": lambda zz: (Acon @ zz - lo_c)[fin_lo]},
                    {"type": "ineq", "fun": lambda zz: (hi_c - Acon @ zz)[fin_hi]}]
            r2 = minimize(lambda zz: 0.5 * zz @ H @ zz + q @ zz, np.zeros(nz), jac=lambda zz: H @ zz + q,
                          constraints=cons, method="SLSQP", options={"maxiter": 300})
            status = "solved" if r2.success else str(r2.message)
            if r2.success:
                z = r2.x
            else:
                rec["reason_codes"].append("SOLVER_FAILURE")
        solve_s = time.perf_counter() - t0
        rec.update(solver=solver, solver_status=status, solve_time_s=solve_s)
        if solve_s > cfg.time_budget_s and "TIMEOUT" not in rec["reason_codes"]:
            rec["reason_codes"].append("TIMEOUT")
        if z is None or rec["reason_codes"]:
            rec["steady_targets"] = {k: v for k, v in tg.items() if k != "u_s"}
            return self._finish(rec, t0)
        dU = z[:nz_u]
        slack = z[nz_u:]
        Y = F + np.einsum("kyz,z->ky", G, dU)
        Uk = np.array([u_prev + M[k] @ dU for k in range(Np)])
        # remove solver round-off (OSQP tolerance) so published moves never exceed the
        # configured absolute and first-move rate limits by a few parts per million
        for i, n in enumerate(U_NAMES):
            if n in en:
                Uk[:, i] = np.clip(Uk[:, i], en[n]["lo"], en[n]["hi"])
                Uk[0, i] = u_prev[i] + np.clip(Uk[0, i] - u_prev[i], -en[n]["rate"], en[n]["rate"])
        # validate candidate on the nonlinear reduced model (block-wise)
        val = self.validate(x_hat, Uk, d, starts, L, hard)
        # active constraints
        act = [labels[i] for i in range(len(labels)) if
               (np.isfinite(hi_c[i]) and abs(Acon[i] @ z - hi_c[i]) < 1e-5 * max(1, abs(hi_c[i])))
               or (np.isfinite(lo_c[i]) and abs(Acon[i] @ z - lo_c[i]) < 1e-5 * max(1, abs(lo_c[i])))]
        act = [a for a in act if not a.startswith("slack") and ":frozen" not in a]
        obj_track = float(sum(cv["Q"] / cv["scale"] ** 2 * np.sum((Y[:, YI[cv["name"]]] - r_vec[cv["name"]]) ** 2)
                              for cv in cfg.cvs if cv["name"] in r_vec))
        obj_move = float(sum(en.get(n, {"R": 0})["R"] / sc_u[i] ** 2 * np.sum(dU[i::nu] ** 2) for i, n in enumerate(U_NAMES)))
        slag_tph = 50.0
        econ = breakdown(Uk[0], slag_tph, float(Y[0, YI["slag_Cu_wt"]]), cfg.prices)
        # uncertainty of first-step predictions from estimator covariance
        ystd = None
        if P_x is not None:
            Cm = J["C"]
            ystd = np.sqrt(np.clip(np.diag(Cm @ P_x @ Cm.T), 0, None))
        if not val["ok"]:
            rec["reason_codes"].append("VALIDATION_FAILED")
            rec["validation"] = val
            return self._finish(rec, t0)
        u_rec = Uk[0]
        rec.update(
            status="recommendation", reason_codes=["OK"],
            first_move={n: float(u_rec[i] - u_prev[i]) for i, n in enumerate(U_NAMES)},
            recommended_u={n: float(u_rec[i]) for i, n in enumerate(U_NAMES)},
            current_u={n: float(u_prev[i]) for i, n in enumerate(U_NAMES)},
            mv_trajectory={n: Uk[:, i].tolist() for i, n in enumerate(U_NAMES)},
            cv_prediction={n: Y[:, YI[n]].tolist() for n in [c["name"] for c in cfg.cvs]},
            cv_free_response={n: F[:, YI[n]].tolist() for n in [c["name"] for c in cfg.cvs]},
            cv_prediction_std_first_step={n: float(ystd[YI[n]]) for n in Y_NAMES} if ystd is not None else None,
            time_axis_min=[(k + 1) * cfg.dt_s / 60 for k in range(Np)],
            references=r_vec, steady_targets={k: v for k, v in tg.items() if k != "u_s"},
            active_constraints=sorted(set(a.split("@")[0] for a in act)),
            slacks={f"{soft[i // 2]['name']}:{'lo' if i % 2 == 0 else 'hi'}": float(slack[i]) for i in range(ns)},
            objective=dict(total=float(0.5 * z @ H @ z + q @ z), tracking=obj_track, move=obj_move,
                           slack=float(cfg.slack_quadratic * slack @ slack + cfg.slack_linear * slack.sum())),
            economics_first_step=econ, validation=val,
            dcs_mapping={m["name"]: m["dcs_loop"] for m in cfg.mvs},
        )
        self.last_valid = rec
        return self._finish(rec, t0)

    def validate(self, x0, Uk, d, starts, L, hard) -> dict:
        """Simulate the nonlinear reduced model block-wise with the planned moves
        and check hard CV limits and state validity."""
        x = np.asarray(x0, float).copy()
        viol = []
        try:
            for b, s in enumerate(starts):
                steps = (starts[b + 1] - s) if b + 1 < len(starts) else (len(Uk) - s)
                if steps <= 0:
                    continue
                x = self.m.f(x, Uk[s], d, self.cfg.dt_s * steps)
                y = self.m.h(x, Uk[s])
                for cv in hard:
                    v = y[YI[cv["name"]]]
                    if cv.get("hi") is not None and v > cv["hi"] * 1.01:
                        viol.append(f"{cv['name']}={v:.1f} > {cv['hi']}")
                    if cv.get("lo") is not None and v < cv["lo"] * 0.99:
                        viol.append(f"{cv['name']}={v:.1f} < {cv['lo']}")
                if not (1300 < x[5] < 1800):
                    viol.append("temperature outside model validity")
        except Exception as exc:
            viol.append(f"nonlinear model error: {exc}")
        return dict(ok=not viol, violations=viol, method="block-wise nonlinear reduced model")

    def _finish(self, rec, t0):
        rec["total_time_s"] = time.perf_counter() - t0
        rec["reason_text"] = [REASONS.get(c, c) for c in rec["reason_codes"]]
        self.log.append({k: rec.get(k) for k in ("id", "status", "reason_codes", "solve_time_s", "total_time_s")})
        self.log = self.log[-500:]
        return rec
