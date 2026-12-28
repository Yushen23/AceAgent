"""内置离散 Python 模型。逐日补货，未满足的需求不结转。"""

from time import perf_counter

import numpy as np

from aceagent.contracts import Observation
from aceagent.core.registry import Tool


def simulate(demand, rate):
    stock = 0.0
    rows = []
    for q in demand:
        available = stock + rate
        shortage = max(0.0, q - available)
        stock = max(0.0, available - q)
        rows.append((stock, shortage))
    return np.asarray(rows, dtype=float).T


def balance(demand, rate, series):
    if series.shape != (2, len(demand)) or not np.isfinite(series).all() or (series < 0).any():
        raise ValueError("库存输出无效")
    stock, lost = series
    if np.any(lost > demand) or np.any(stock * lost > 0):
        raise ValueError("库存与缺货不一致")
    residual = np.r_[0, stock[:-1]] + rate - np.asarray(demand) + lost - stock
    if not np.allclose(residual, 0, atol=1e-8):
        raise ValueError("逐日物料平衡失败")
    return float(np.max(abs(residual)))


def register(r):
    r.add(
        Tool(
            "inventory",
            "inventory",
            dict(demand="vector", rate="scalar"),
            "series",
            simulate,
            "逐日库存仿真",
        )
    )
    r.add(
        Tool(
            "balance",
            "inventory",
            dict(demand="vector", rate="scalar", series="series"),
            "quality",
            balance,
            "逐日守恒及非负检查",
        )
    )


def compute(rt, t):
    start = perf_counter()
    spec = rt.plan.spec
    sources = dict(demand="vector", rate="scalar")
    links = dict(demand="demand", rate="rate")
    steps = dict(series=("inventory", links), balance=("balance", dict(**links, series="series")))
    data = rt.registry.execute(
        sources, steps, dict(demand=spec.demand, rate=t.point[spec.parameter]), rt.pins
    )
    obs = Observation(
        trial=t,
        status="complete",
        verdict="pass",
        calls=0,
        elapsed=perf_counter() - start,
        metrics={"balance": data["balance"]},
        message="库存守恒检查通过",
    )
    return obs, (np.arange(1, len(spec.demand) + 1), data["series"])
