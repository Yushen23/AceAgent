"""边值模型和网格证据采集。"""

from time import perf_counter

import numpy as np

from aceagent.contracts import Data, Observation
from aceagent.core.registry import Missing, Tool
from tools.solvers import boundary as fd

NAME = "bvp_1d"


class Problem(Data):
    q: str
    f: str
    left: float
    right: float


def register(r):
    for name, ports, out, fn, desc in [
        ("fd2", dict(problem="bvp", n="integer"), "matrix", fd.assemble, "二阶中心差分"),
        ("banded", dict(system="matrix"), "nodes", fd.banded, "带状矩阵直接解法"),
        ("sparse", dict(system="matrix"), "nodes", fd.sparse, "稀疏矩阵直接解法"),
        ("residual", dict(system="matrix", nodes="nodes"), "quality", fd.check, "检查边界和代数残差"),
        ("refine3", dict(previous="pair", nodes="nodes"), "estimate", fd.refine, "三层网格收敛验证"),
        ("exact", dict(problem="bvp", nodes="nodes"), "comparison", fd.exact, "正弦制造解节点误差"),
    ]:
        r.add(Tool(name, NAME, ports, out, fn, desc))


def methods(r):
    return [
        k for k, t in r.items.items() if t.group == NAME and t.output == "nodes" and k not in r.disabled
    ]


def catalog(r, text):
    for key in ("fd2", "residual", "refine3"):
        r.require(key)
    if not methods(r):
        raise Missing("缺少三对角求解器")
    return {name: obj for name, obj in r.catalog(NAME, text).items() if name != "exact"}


def pins(r, p):
    catalog(r, "")
    if not set(p.methods) <= set(methods(r)):
        raise Missing("方案含未注册或停用的边值求解器")
    extra = ["exact"] if fd.analytic(p.problem) and "exact" not in r.disabled else []
    return r.pin(["fd2", "residual", "refine3", *p.methods, *extra])


def dependencies(t, by_id):
    return [
        k
        for k in t.refs
        if k not in by_id or by_id[k].status != "complete" or by_id[k].trial.method != t.method
    ]


def pipeline(reg, approved, problem, method, n, earlier):
    sources = dict(problem="bvp", n="integer", previous="pair")
    steps = dict(
        matrix=("fd2", dict(problem="problem", n="n")),
        nodes=(method, dict(system="matrix")),
        residual=("residual", dict(system="matrix", nodes="nodes")),
    )
    if len(earlier) == 2:
        steps["estimate"] = ("refine3", dict(previous="previous", nodes="nodes"))
    if "exact" in approved:
        steps["exact"] = ("exact", dict(problem="problem", nodes="nodes"))
    return reg.execute(sources, steps, dict(problem=problem, n=n, previous=earlier), approved)


def selfcheck(reg, p):
    approved = pins(reg, p)
    test = Problem(q="0", f="(1*pi)^2*sin(1*pi*x)", left=0, right=0)
    for method in p.methods:
        grids = []
        for n in [8, 16, 32]:
            out = pipeline(reg, approved, test, method, n, grids)
            grids.append(out["nodes"])
        if not 1.95 < out["estimate"].get("order", 0) < 2.05 or fd.exact(test, grids[-1]) > 0.001:
            raise Missing(method + " 边值工具链自检失败")


def compute(rt, t, progress):
    start = perf_counter()
    n = int(t.point["N"])
    earlier = []
    for key in t.refs:
        x, y = rt.store.arrays(rt.s["id"], key)
        if (
            not np.array_equal(x, np.linspace(0, 1, len(x)))
            or y.shape != (1, len(x))
            or not np.isfinite(y).all()
        ):
            raise ValueError("历史网格数据异常")
        earlier.append(y[0])
    if earlier and len(earlier[-1]) != n // 2 + 1:
        raise ValueError("依赖网格与当前层不兼容")
    result = pipeline(rt.registry, rt.pins, rt.plan.problem, t.method, n, earlier)
    metrics = dict(residual=result["residual"], **result.get("estimate", {}))
    if "exact" in result:
        metrics["node_error"] = result["exact"]
    if len(earlier) == 2 and not fd.resolved(rt.plan.problem, n):
        metrics.pop("estimate", None)
    estimate = metrics.get("estimate")
    verdict = "unverified"
    message = "不足三层" if len(earlier) < 2 else "差值太小或观测阶越界，估计不可用"
    if len(earlier) == 2 and not fd.resolved(rt.plan.problem, n):
        message = "显式谐波在最粗层分辨不足，暂不估计"
    if estimate is not None:
        verdict = "pass" if max(estimate, metrics.get("node_error", 0)) <= rt.plan.target else "miss"
        message = "仅已测节点的估计"
    o = Observation(
        trial=t,
        status="complete",
        calls=0,
        elapsed=perf_counter() - start,
        verdict=verdict,
        metrics=metrics,
        message=message,
    )
    return o, (np.linspace(0, 1, n + 1), np.asarray([result["nodes"]]))
