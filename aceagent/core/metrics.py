"""输出指标需要明确的模型类型和已验证的数据。"""

import numpy as np

from aceagent.core.registry import Tool

LABELS = {
    "terminal": "终点状态",
    "peak_abs": "采样节点最大绝对值",
    "midpoint": "中点值 u(0.5)",
    "shortage": "累计缺货量",
    "ending_stock": "期末库存",
}


def register(r):
    for key, fn in {
        "terminal": lambda series: series[0, -1],
        "peak_abs": lambda series: np.max(abs(series[0])),
        "midpoint": lambda series: series[0, series.shape[1] // 2],
        "shortage": lambda series: series[1].sum(),
        "ending_stock": lambda series: series[0, -1],
    }.items():
        r.add(Tool(key, "metrics", {"series": "verified_series"}, "scalar", fn, LABELS[key]))


def extract(rt, obs, arrays):
    if obs.status != "complete" or obs.verdict != "pass" or arrays is None:
        return
    key = rt.plan.metric
    output = rt.registry.execute(
        {"data": "verified_series"}, {"value": (key, {"series": "data"})}, {"data": arrays[1]}, rt.pins
    )
    value = float(output["value"])
    if not np.isfinite(value):
        raise ValueError("响应指标不是有限值")
    obs.metrics["response"] = value
