"""Economic stage cost (linear in u plus slag-Cu loss via the linearised output).

Basis (documented, demo prices): $/h of operation. Oxygen, air, fuel and flux
costs are linear in their flows; copper lost to slag is priced on the slag Cu
output times slag rate (linearised); throughput credit is optional (default 0).
No term is counted twice: Cu loss is not also included in a recovery credit.
"""
from __future__ import annotations

import numpy as np

from app.physics.reduced import U_NAMES


def cost_vector(prices: dict) -> np.ndarray:
    c = np.zeros(len(U_NAMES))
    c[U_NAMES.index("oxygen_stream_Nm3h")] = prices.get("oxygen_per_Nm3", 0.0)
    c[U_NAMES.index("air_stream_Nm3h")] = prices.get("air_per_Nm3", 0.0)
    c[U_NAMES.index("settler_burner_fuel_kgph")] = prices.get("fuel_per_kg", 0.0)
    c[U_NAMES.index("flux_tph")] = prices.get("flux_per_t", 0.0)
    c[U_NAMES.index("dry_concentrate_tph")] = -prices.get("concentrate_throughput_per_t", 0.0)
    return c  # $/h per unit of u


def breakdown(u: np.ndarray, slag_tph: float, slag_cu_wt: float, prices: dict) -> dict:
    c = cost_vector(prices)
    items = {n: float(c[i] * u[i]) for i, n in enumerate(U_NAMES) if c[i] != 0}
    items["cu_in_slag"] = float(slag_tph * slag_cu_wt / 100 * prices.get("cu_in_slag_per_t", 0.0))
    items["total_per_h"] = float(sum(items.values()))
    return items
