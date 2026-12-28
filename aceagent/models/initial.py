"""显式初值模型和可用工具。"""

from aceagent.catalog import METHODS, SAMPLERS
from aceagent.core.registry import Missing, Tool
from tools.verification.trajectory import assess

NAME = "ivp"


def integrate(request):
    from aceagent.runtime import scheduler

    return scheduler.solve(*request)


def verify(plan, result, refs):
    o, arrays = result
    if arrays is not None:
        assess(plan, o, arrays, refs)
    return result


def register(reg):
    for name, hint in METHODS.items():
        tags = ("刚性", "stiff") if name in ("Radau", "BDF", "LSODA") else ("nonstiff",)
        reg.add(Tool(name, NAME, {"request": "ivp_task"}, "trajectory", integrate, hint, tags=tags))
    reg.add(
        Tool(
            "trajectory",
            NAME,
            dict(plan="ivp", result="trajectory", refs="references"),
            "checked",
            verify,
            "初值、有限性、双参考与全网格偏差",
        )
    )


def catalog(reg, text):
    reg.require("trajectory")
    available = reg.catalog(NAME, text)
    if len(available) < 3:
        raise Missing("初值实验至少需要两个可用参考方法")
    return dict(
        solvers={k: v["description"] for k, v in available.items() if k != "trajectory"},
        sampling=SAMPLERS,
        verification=available["trajectory"]["description"],
    )


def pins(reg, p):
    return reg.pin([*p.methods, *p.references, "trajectory"])


def compute(rt, t, progress):
    sources = dict(request="ivp_task", plan="ivp", refs="references")
    steps = dict(
        result=(t.method, dict(request="request")),
        checked=("trajectory", dict(plan="plan", result="result", refs="refs")),
    )
    data = dict(
        request=(rt.plan, t, rt.budget.rhs, rt.check_time, progress),
        plan=rt.plan,
        refs=[rt.store.arrays(rt.s["id"], k) for k in t.refs],
    )
    return rt.registry.execute(sources, steps, data, rt.pins)["checked"]


def dependencies(t, by_id):
    return [k for k in t.refs if k not in by_id or by_id[k].verdict != "reference"]


def selfcheck(reg, p):
    # 求解器在独立短初值问题上核对已知答案
    import numpy as np
    from scipy.integrate import solve_ivp

    for name in set(p.methods + p.references):
        reg.require(name)
        result = solve_ivp(lambda t, y: -y, [0, 1], [1.0], method=name, rtol=1e-7, atol=1e-10)
        if not result.success or abs(result.y[0, -1] - np.exp(-1)) > 1e-5:
            raise Missing(name + " 启用自检未通过")
