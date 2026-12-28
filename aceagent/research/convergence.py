"""一维线性边值实验。网格级数和估计语义不进入通用 Agent。"""

from typing import Literal

from pydantic import Field, StrictInt, model_validator

from aceagent.contracts import Data, Decision, Trial
from aceagent.models.boundary import Problem, catalog, methods, pins
from aceagent.models.boundary import compute as compute
from aceagent.models.boundary import dependencies as dependencies
from aceagent.models.boundary import pipeline as pipeline
from aceagent.models.boundary import register as register
from aceagent.models.boundary import selfcheck as selfcheck
from aceagent.runtime.policy import validate_evidence
from tools.solvers import boundary as fd

NAME = "bvp_1d"


class Levels(Data):
    method: str
    levels: list[StrictInt] = Field(min_length=1, max_length=11)
    purpose: str = Field(min_length=1, max_length=800)


class Plan(Data):
    domain: Literal["bvp_1d"] = NAME
    problem: Problem
    methods: list[str] = Field(min_length=1, max_length=12)
    target: float = Field(gt=0, le=1)
    start: StrictInt = Field(ge=8, le=2048)
    limit: StrictInt = Field(ge=32, le=8192)
    first: Levels
    strategy: str = Field(min_length=1, max_length=1500)
    supervision: str = Field(min_length=1, max_length=900)
    acceptance: str = "连续三层倍增网格，观测阶 1.8 至 2.2，估计值不超过目标，代数残差 ≤ 1e-8。"

    @model_validator(mode="after")
    def valid(self):
        if len(set(self.methods)) != len(self.methods) or self.first.method not in self.methods:
            raise ValueError("求解器重复或未授权")
        if self.start * 4 > self.limit or self.first.levels != [
            self.start,
            self.start * 2,
            self.start * 4,
        ]:
            raise ValueError("首批必须是从起点开始的连续三层倍增网格，且不超过上限")
        return self


class Review(Decision):
    batch: Levels | None = None


PLAN = """根据研究问题规划一维边值实验，已确定在 [0,1] 解 -u''+q(x)u=f(x)，假设光滑且 q 非负。仅支持研究倍增网格的节点偏差估计。目标不适用请返回 {"question":"需要说明的缺口"}。
返回 JSON 如 {"methods":["banded","sparse"],"start":16,"limit":1024,"target":0.0002,"first":{"method":"banded","levels":[16,32,64],"purpose":"测量阶数"},"strategy":"选择方法和范围的依据","supervision":"异常和切换条件"}。
按用户目标选择已安装的求解器、起点(8至2048)、上限(最多8192)和估计阈值。首批三个连续倍增层。禁止输出 problem 或编造真解。"""
instruction = """监督一维边值实验。按 observations 和 verification 判断，结合上一轮评估与新观测，引用本批真实编号。三层的观测阶在1.8至2.2才使用 D2/3，这是节点估计，无严格全域误差保证。首个达标后 finish，禁止把残差当作验收。缺证据时从 remaining_levels 对应方法的开头连续选择一级或多级，可换授权方法但需重新积累三层。无可执行方案或额度不足时 stop，需要用户补充时 ask。
只输出 JSON 如 {"assessment":{"summary":"实测与上轮预期对比","evidence":["T003"],"gaps":"局限"},"action":"continue","reason":"决策依据","hypothesis":"假设","expected":"可检验预期","batch":{"method":"banded","levels":[128,256],"purpose":"加密"}}。非 continue 时 batch 必须为 null。"""


def propose(model, task, budget, extra, r, references=None):
    from aceagent.agent.retrieval import RULE, References

    problem = Problem(**fd.parse(task))
    directory = catalog(r, task.objective)
    answer = model.ask(
        PLAN + RULE,
        dict(
            task=task.model_dump(),
            budget=budget.model_dump(),
            catalog=directory,
            solvers=methods(r),
            discussion=extra,
            **(references or References()).planning(task, r),
            analytic_check=bool(fd.analytic(problem) and "exact" not in r.disabled),
        ),
    )
    if answer.get("question"):
        raise ValueError("需要补充 · " + str(answer["question"])[:500])
    answer.pop("acceptance", None)
    p = Plan.model_validate({**answer, "problem": problem})
    pins(r, p)
    preview(task, p, budget)
    return p


def preview(task, plan, budget):
    if fd.parse(task) != plan.problem.model_dump():
        raise ValueError("边值方程或边界变化，请重新规划")
    fd.assemble(plan.problem, plan.start)
    return compile(plan, plan.first, [], 1, budget.trials)


def ladder(p, h, method):
    n = p.start
    used = {o.trial.point["N"] for o in h if o.trial.method == method and o.status == "complete"}
    levels = []
    while n <= p.limit:
        if n not in used:
            levels.append(n)
        n *= 2
    return levels


def compile(plan, batch, history, number, available, revision=1, skipped=0):
    method = batch.method
    if method not in plan.methods:
        raise ValueError("方法未授权")
    if len(batch.levels) > available:
        raise ValueError("求解次数超过剩余额度")
    if batch.levels != ladder(plan, history, method)[: len(batch.levels)]:
        raise ValueError("网格重复、跳级或超过授权上限")
    seen = {
        int(o.trial.point["N"]): o.trial.id
        for o in history
        if o.trial.method == method and o.status == "complete"
    }
    queue = []
    for n in batch.levels:
        ident = f"T{len(history) + skipped + len(queue) + 1:03}"
        refs = [seen[k] for k in (n // 4, n // 2) if k in seen]
        queue.append(
            Trial(
                id=ident,
                batch=number,
                role="candidate",
                method=method,
                rtol=None,
                point={"N": n},
                refs=refs,
                decision=f"D{number:03}",
                revision=revision,
            )
        )
        seen[n] = ident
    return queue


def trigger(o, history):
    if o.verdict == "pass":
        return "已达到网格估计门槛，提前复审"
    if o.status != "complete":
        return "网格计算失效"
    if o.verdict == "unverified" and len(o.trial.refs) == 2:
        return "收敛证据不足"
    return ""


def coverage(plan, h):
    good = [o for o in h if o.verdict == "pass" and o.status == "complete"]
    best = min(good, key=lambda x: x.trial.point["N"]) if good else None
    return dict(
        met=bool(best),
        first_N=int(best.trial.point["N"]) if best else None,
        gaps=[] if best else ["没有满足三层收敛检查和估计门槛的网格"],
        scope="仅已测节点和授权序列",
    )


def validate(decision, history, plan):
    validate_evidence(decision, history)
    met = coverage(plan, history)["met"]
    if decision.action == "finish" and not met:
        raise ValueError("验收缺口 · 缺少有效网格证据")
    if decision.action == "continue" and met:
        raise ValueError("首次达标目标已实现，请结束")


def context(s, h):
    p = Plan.model_validate(s["plan"])
    rows = [
        dict(
            id=o.trial.id,
            method=o.trial.method,
            batch=o.trial.batch,
            N=o.trial.point["N"],
            refs=o.trial.refs,
            verdict=o.verdict,
            status=o.status,
            metrics=o.metrics,
            message=o.message,
        )
        for o in h
    ]
    return dict(
        task=s["task"],
        approved=s["plan"],
        observations=rows,
        memory=dict(
            last_assessment=s["reviews"][-1]["assessment"] if s["reviews"] else None,
            current=[row for row in rows if row["batch"] == s["batch"]],
        ),
        remaining_levels={k: ladder(p, h, k) for k in p.methods},
        verification=coverage(p, h),
        remaining_trials=s["budget"]["trials"] - len(h),
        remaining_calls=s["budget"]["calls"] - s["calls"],
        corrections=s["feedback"][-3:],
        answered=s["answers"][-2:],
        skipped=s["skipped"][-6:],
    )
