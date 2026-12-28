import math
import re

from aceagent.agent.prompts import BATCH, PLAN
from aceagent.agent.recognition import resolve
from aceagent.agent.retrieval import RULE, References
from aceagent.catalog import verify_methods
from aceagent.contracts import ExperimentPlan
from tools.models.ode import equations, system
from tools.sampling.points import sample


def fixed_parameters(conditions, rhs):
    """只接受独立、明确标为固定值且在方程中出现的参数声明。"""
    result = {}
    assignment = r"([^\W\d]\w*)\s*=\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)"
    for part in re.split(r"[,，;；。\n]", conditions):
        text = part.strip()
        match = re.fullmatch(assignment + r"\s*固定", text) or re.fullmatch(
            r"固定\s*" + assignment, text
        )
        if not match:
            continue
        name, raw = match.groups()
        if name in rhs or not any(re.search(rf"\b{name}\b", eq) for eq in rhs.values()):
            continue
        value = float(raw)
        if not math.isfinite(value) or result.get(name, value) != value:
            raise ValueError(f"请核对固定参数 {name}，需要唯一的有限数值")
        result[name] = value
    return result


def propose(model, task, budget, extra="", disabled=(), *, references=None):
    from aceagent.core.capabilities import detect
    from aceagent.extensions import ivp, mesh, registry
    from aceagent.research import exploration

    recognized = False
    if (task.model_kind == "auto" or task.study == "auto") and getattr(
        model, "supports_task_recognition", False
    ):
        recognized = resolve(model, task)
    if not recognized:
        kind, study = detect(task)
        task._planning_calls = 1
    else:
        kind, study = task.model_kind, task.study
    r = registry(disabled)
    references = references or References()
    if study == "exploration":
        return exploration.propose(model, task, budget, extra, r, references)
    if kind == "bvp_1d":
        return mesh.propose(model, task, budget, extra, r, references)
    catalog = ivp.catalog(r, task.objective)

    rhs = equations(task.equations)
    fixed = fixed_parameters(task.conditions, rhs)
    answer = model.ask(
        PLAN + BATCH + RULE,
        dict(
            task=task.model_dump(),
            rhs=rhs,
            fixed_parameters=fixed,
            budget=budget.model_dump(),
            catalog=catalog,
            discussion=extra,
            **references.planning(task, r),
        ),
    )
    if answer.get("question"):
        raise ValueError("需要补充 · " + str(answer["question"])[:600])
    if "coverage" not in answer:
        raise ValueError("规划缺少结构化验收条件 coverage，请重新规划")
    bounds = dict(answer.get("bounds", {}))
    for name, value in fixed.items():
        if tuple(bounds.setdefault(name, (value, value))) != (value, value):
            raise ValueError(f"模型给出的范围与固定参数 {name}={value:g} 冲突，请重新规划")
    p = ExperimentPlan.model_validate({**answer, "rhs": rhs, "bounds": bounds})
    verify_methods(p)
    ivp.pins(r, p)
    points = sample(p, p.first)
    if p.first.sampling == "explicit":
        p.first.points = points
    system(p, points[0])
    return p
