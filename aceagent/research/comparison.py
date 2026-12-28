"""初值实验的专用规则和工具绑定。"""

from aceagent.agent.context import review_context
from aceagent.agent.prompts import BATCH, REVIEW
from aceagent.contracts import Decision, ExperimentPlan
from aceagent.models.initial import catalog as catalog
from aceagent.models.initial import compute as compute
from aceagent.models.initial import dependencies as dependencies
from aceagent.models.initial import pins as pins
from aceagent.models.initial import register as register
from aceagent.models.initial import selfcheck as selfcheck
from aceagent.runtime.policy import compile_batch, validate_decision
from tools.models.ode import equations

NAME = "ivp"
Plan = ExperimentPlan
Review = Decision
instruction = REVIEW + BATCH
compile = compile_batch
validate = validate_decision
context = review_context


def trigger(o, history):
    if o.verdict == "invalid" and o.trial.role == "reference":
        return "参考轨迹冲突"
    if len(history) >= 2 and all(
        x.trial.batch == o.trial.batch and x.status in ("failed", "cap") for x in history[-2:]
    ):
        return "连续两次求解失败或超限"
    return ""


def preview(task, plan, budget):
    if plan.rhs != equations(task.equations):
        raise ValueError("方程有变动，请重新规划")
    queue = compile_batch(plan, plan.first, [], 1, budget.trials)
    c = plan.coverage
    minimum = max(c.min_methods, c.min_passing, len(c.required_methods))
    first = {tuple(sorted(t.point.items())) for t in queue}

    def missing(key):
        if key not in first:
            return 2 + minimum
        return max(
            0, minimum - len(plan.first.methods), len(set(c.required_methods) - set(plan.first.methods))
        )

    extra = (
        sum(missing(tuple(sorted(p.items()))) for p in c.required_points)
        if c.required_points
        else min(missing(k) for k in first)
    )
    if len(queue) + extra > budget.trials:
        raise ValueError(f"首批与必测条件至少需要 {len(queue) + extra} 次求解，请核对预算或验收条件")
    return queue
