"""将单参数样本展开为可计量、可恢复的底层试验。"""

from types import SimpleNamespace

from aceagent.contracts import Trial
from aceagent.core.capabilities import MODELS
from aceagent.core.registry import Missing
from aceagent.models import boundary, initial, inventory
from tools.solvers import boundary as fd


def choices(reg, kind):
    if kind == "ivp":
        names = list(initial.catalog(reg, "")["solvers"])
        if len(names) < 3:
            raise Missing("探索需要一个候选和两种不同的参考方法")
        return names
    if kind == "bvp_1d":
        boundary.catalog(reg, "")
        return boundary.methods(reg)
    reg.require("balance")
    reg.require("inventory")
    return ["inventory"]


def references(methods, solver):
    return [m for m in ("Radau", "DOP853", "LSODA", "BDF", "RK45") if m in methods and m != solver][:2]


def pins(reg, p):
    kind = p.spec.kind
    names = choices(reg, kind)
    if p.method not in names:
        raise Missing("求解器未启用或与模型不兼容")
    keys = [p.method, p.metric]
    if kind == "ivp":
        if (
            len(set([p.method, *p.references])) != 3
            or len(p.references) != 2
            or not set(p.references) <= set(names)
        ):
            raise Missing("必须提供与候选不同的两条已启用参考路径")
        keys += p.references + ["trajectory"]
    elif kind == "bvp_1d":
        keys += ["fd2", "refine3", "residual"]
    else:
        keys += ["balance"]
    return reg.pin(keys)


def selfcheck(reg, p):
    if p.spec.kind == "ivp":
        initial.selfcheck(reg, SimpleNamespace(methods=[p.method], references=p.references))
    elif p.spec.kind == "bvp_1d":
        boundary.selfcheck(reg, SimpleNamespace(methods=[p.method], problem=p.spec.at(p.bounds[0])))
    else:
        example = reg.require("inventory").run([4.0, 2.0], 3.0)
        reg.require("balance").run([4.0, 2.0], 3.0, example)
        if example.tolist() != [[0.0, 1.0], [1.0, 0.0]]:
            raise Missing("库存自检失败")


def validate_inputs(p):
    if p.metric not in MODELS[p.spec.kind].outputs:
        raise ValueError("模型不支持所选输出指标")
    if p.spec.kind == "bvp_1d":
        for k in p.bounds:
            fd.assemble(p.spec.at(k), p.grid // 4)


def expand(p, k, number, start, revision, prediction):
    base = {p.spec.parameter: k}
    ids = []

    def make(method, role="candidate", rtol=None, **extra):
        key = f"T{start + len(ids):03d}"
        t = Trial(
            id=key,
            batch=number,
            point={**base, **extra},
            method=method,
            role=role,
            refs=list(ids),
            decision=f"D{number:03}",
            revision=revision,
            rtol=rtol,
            prediction=prediction if role == "candidate" else None,
        )
        ids.append(key)
        return t

    if p.spec.kind == "ivp":
        return [make(m, "reference", min(1e-10, p.target / 100)) for m in p.references] + [
            make(p.method, rtol=p.rtol)
        ]
    if p.spec.kind == "bvp_1d":
        return [make(p.method, "reference", N=n) for n in (p.grid // 4, p.grid // 2)] + [
            make(p.method, N=p.grid)
        ]
    return [make(p.method)]


def dependencies(t, history):
    def valid(key):
        o = history.get(key)
        if not o or o.status != "complete" or o.verdict != "reference":
            return False
        return (
            all(t.point.get(k) == v for k, v in o.trial.point.items() if k != "N")
            and o.trial.batch == t.batch
        )

    return [key for key in t.refs if not valid(key)]


def validate_trial(rt, t):
    """恢复时用已确认的模型和批次重建本点的引用关系。"""
    p = rt.plan
    k = t.point.get(p.spec.parameter)
    batch = rt.s["batches"][-1]
    if t.batch != rt.s["batch"] or k not in batch["points"] or not p.bounds[0] <= k <= p.bounds[1]:
        raise Missing("待执行点与授权批次不符")
    predictions = batch.get("predictions", [])
    value = predictions[batch["points"].index(k)] if predictions else None
    template = expand(p, k, t.batch, 1, t.revision, value)
    history = {o.trial.id: o.trial for o in rt.history}
    chain = [history[key] for key in t.refs] + [t]
    if len(chain) > len(template):
        raise Missing("本点前序计算个数异常")
    for i, (actual, expected) in enumerate(zip(chain, template)):
        if (
            actual.method != expected.method
            or actual.role != expected.role
            or actual.point != expected.point
            or actual.rtol != expected.rtol
            or actual.refs != t.refs[:i]
            or actual.prediction != expected.prediction
        ):
            raise Missing("计算步骤与已批方法、网格或预测不一致")


def run(rt, t, progress):
    p = rt.plan
    spec = p.spec
    if spec.kind == "inventory":
        return inventory.compute(rt, t)
    ctx = SimpleNamespace(
        registry=rt.registry,
        pins=rt.pins,
        budget=rt.budget,
        s=rt.s,
        store=rt.store,
        check_time=rt.check_time,
    )
    if spec.kind == "ivp":
        ctx.plan = SimpleNamespace(
            rhs=spec.rhs,
            initial=spec.initial,
            time=spec.time,
            bounds={spec.parameter: p.bounds},
            target=p.target,
            grid=p.grid,
        )
        progress.high = spec.time[0]
        return initial.compute(ctx, t, progress)
    ctx.plan = SimpleNamespace(problem=spec.at(t.point[spec.parameter]), target=p.target)
    obs, arrays = boundary.compute(ctx, t, progress)
    if t.role == "reference" and obs.status == "complete":
        obs.verdict = "reference"
        obs.message = "本点的前序网格，尚未形成独立样本"
    return obs, arrays
