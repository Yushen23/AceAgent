"""共享的单参数响应研究。一个有效样本可包含多次计算。"""

import math
from typing import Literal

from pydantic import Field, StrictInt, model_validator

from aceagent.agent.retrieval import RULE, References
from aceagent.contracts import Data, Decision
from aceagent.core import metrics
from aceagent.core.capabilities import MODELS, detect, require
from aceagent.core.metrics import LABELS
from aceagent.models import inputs, inventory, sampling
from aceagent.runtime.policy import validate_evidence

NAME = "exploration"
ACCEPTANCE = "两端均有效，达到约定不同参数点数，且至少两批提供有效样本。仅描述实测点。"


def register(reg):
    inventory.register(reg)
    metrics.register(reg)


class SampleBatch(Data):
    points: list[float] = Field(min_length=1, max_length=24)
    predictions: list[float] = Field(default_factory=list, max_length=24)
    purpose: str = Field(min_length=1, max_length=600)

    @model_validator(mode="after")
    def aligned(self):
        if self.predictions and len(self.predictions) != len(self.points):
            raise ValueError("预测数与参数点数不符")
        return self


class Plan(Data):
    domain: Literal["exploration"] = NAME
    spec: inputs.Spec
    bounds: tuple[float, float]
    method: str
    references: list[str] = Field(default_factory=list)
    metric: str
    minimum: StrictInt = Field(ge=3, le=60)
    target: float = Field(default=1e-4, ge=1e-10, le=0.1)
    rtol: float = Field(default=1e-8, ge=1e-12, le=0.01)
    grid: StrictInt = Field(default=256, ge=32, le=8192)
    first: SampleBatch
    strategy: str = Field(min_length=1, max_length=1200)
    supervision: str = Field(min_length=1, max_length=800)
    acceptance: Literal[ACCEPTANCE] = ACCEPTANCE

    @model_validator(mode="after")
    def validate_plan(self):
        require(self.spec.kind, NAME)
        if not self.spec.limits[0] <= self.bounds[0] < self.bounds[1] <= self.spec.limits[1]:
            raise ValueError("参数范围必须在输入授权以内")
        if self.spec.kind != "ivp" and self.references:
            raise ValueError("该模型不接受轨迹参考")
        if self.spec.kind == "bvp_1d" and self.grid % 8:
            raise ValueError("最细网格区间数须为 8 的倍数")
        if not set(self.bounds) <= set(self.first.points) or len(self.first.points) >= self.minimum:
            raise ValueError("首批需含两个端点，同时为第二批保留至少一个点")
        if self.metric not in MODELS[self.spec.kind].outputs:
            raise ValueError("指标与模型不匹配")
        return self


class Review(Decision):
    batch: SampleBatch | None = None


PLAN = """设计单参数探索，目标描述参数变化与单一指标响应。只选给定 method、metric 之一。用户目标不适用时只返回 {"question":"缺口"}。首批覆盖给定区间两端，可选内点，个数小于 minimum。minimum 为两批合计最少不同有效参数点数（3至60），不得超过 max_points。注意 grid 是初值采样数或边值最细网格区间数（8的倍数，建议256）；target 是数值质量门槛，并非响应值限制。库存模型忽略数值门槛。只返回 JSON，结构 {"method":"可用方法名","metric":"可用指标名","minimum":5,"target":0.0001,"grid":256,"first":{"points":[1,5,9],"purpose":"目的"},"strategy":"方案依据","supervision":"何时补证"}。不要重复问题字段。"""
instruction = """按实测点及上轮预期进行参数探索复审。核对预测偏差，给出可推翻的局部假设，仅以verification判定覆盖，不能把参考计算当成样本。达标用 finish，否则从参数授权范围内选择未测点继续；不能补足时 stop；需要澄清时 ask。禁止修改已批方法和目标。每个点计费见 cost_per_point，保留一次复审。返回 JSON 如 {"assessment":{"summary":"观测与预期的差异","gaps":"尚未验证的范围","evidence":["T003"]},"action":"continue","reason":"为什么追加这些点","hypothesis":"关于响应的假设","expected":"预期趋势","batch":{"points":[2,4],"predictions":[1.2,0.9],"purpose":"验证假设"}}。仅continue时提供 batch，必须给每个新点按顺序提供有限数值预测；其他动作 batch 为 null。引用本批真实编号。"""


def catalog_for(reg, kind):
    methods = sampling.choices(reg, kind)
    outputs = {k: LABELS[k] for k in MODELS[kind].outputs if k not in reg.disabled}
    if not outputs:
        raise ValueError("缺少已启用的响应指标")
    return dict(methods={k: reg.require(k).description for k in methods}, metrics=outputs)


def propose(model, task, budget, extra, r, references=None):
    kind, _ = detect(task)
    spec = inputs.read(task, kind)
    directory = catalog_for(r, kind)
    cost = MODELS[kind].cost
    if budget.calls < 3 or budget.trials < 3 * cost:
        raise ValueError(f"参数探索至少需要 3 次模型请求及 {3 * cost} 次计算")
    answer = model.ask(
        PLAN + RULE,
        dict(
            task=task.model_dump(),
            spec=spec.model_dump(),
            catalog=directory,
            budget=budget.model_dump(),
            cost_per_point=cost,
            max_points=budget.trials // cost,
            discussion=extra,
            **(references or References()).planning(task, r, spec.model_dump(mode="json")),
        ),
    )
    if answer.get("question"):
        raise ValueError("需要补充 · " + str(answer["question"])[:500])
    refs = sampling.references(directory["methods"], answer.get("method")) if kind == "ivp" else []
    p = Plan.model_validate({**answer, "spec": spec, "bounds": spec.limits, "references": refs})
    pins(r, p)
    preview(task, p, budget)
    return p


def preview(task, p, budget):
    kind, study = detect(task)
    if study != NAME or inputs.read(task, kind) != p.spec:
        raise ValueError("任务或条件变动，请重新规划")
    if p.minimum * MODELS[kind].cost > budget.trials:
        raise ValueError("最低样本数超过求解预算")
    if budget.calls < 3:
        raise ValueError("请保留两次复审")
    sampling.validate_inputs(p)
    return compile(p, p.first, [], 1, budget.trials)


pins = sampling.pins
selfcheck = sampling.selfcheck
dependencies = sampling.dependencies


def compile(plan, batch, history, number, available, revision=1, skipped=0):
    cost = MODELS[plan.spec.kind].cost
    if cost * len(batch.points) > available:
        raise ValueError("追加点超过剩余计算预算")
    if number > 1 and not batch.predictions:
        raise ValueError("请逐点提供追加实验的响应预测")
    seen = [o.trial.point[plan.spec.parameter] for o in history]
    if number > 1 and any(
        k in seen and k not in {r["parameter"] for r in samples(plan, history)} for k in plan.bounds
    ):
        raise ValueError("已测端点未通过核验，无法用新点补齐，请停止并说明局限。")
    queue = []
    for i, k in enumerate(batch.points):
        if not plan.bounds[0] <= k <= plan.bounds[1]:
            raise ValueError("参数超出授权")
        if any(math.isclose(k, x, rel_tol=1e-13, abs_tol=0.0) for x in seen):
            raise ValueError("参数点重复，请选择新点")
        seen.append(k)
        prediction = batch.predictions[i] if batch.predictions else None
        queue.extend(
            sampling.expand(
                plan, k, number, len(history) + skipped + len(queue) + 1, revision, prediction
            )
        )
    return queue


def compute(rt, t, progress):
    sampling.validate_trial(rt, t)
    obs, arrays = sampling.run(rt, t, progress)
    metrics.extract(rt, obs, arrays)
    if "response" in obs.metrics and t.prediction is not None:
        delta = obs.metrics["response"] - t.prediction
        if not math.isfinite(delta):
            raise ValueError("预测偏差超出数值范围")
        obs.metrics.update(prediction=t.prediction, delta=delta)
    return obs, arrays


def trigger(o, history):
    if o.verdict == "invalid":
        return "参考验证冲突"
    if o.status != "complete":
        return "样本计算失败，请复审未执行的点"
    if o.trial.role == "candidate" and o.verdict != "pass":
        return "样本质量不足"
    return ""


def samples(p, history):
    return sorted(
        [
            dict(
                id=o.trial.id,
                batch=o.trial.batch,
                parameter=o.trial.point[p.spec.parameter],
                value=o.metrics["response"],
                prediction=o.metrics.get("prediction"),
                delta=o.metrics.get("delta"),
            )
            for o in history
            if o.status == "complete"
            and o.verdict == "pass"
            and o.trial.role == "candidate"
            and "response" in o.metrics
        ],
        key=lambda row: row["parameter"],
    )


def coverage(p, history):
    rows = samples(p, history)
    values = {r["parameter"] for r in rows}
    gaps = []
    if len(values) < p.minimum:
        gaps.append(f"有效点 {len(values)}/{p.minimum}")
    if not set(p.bounds) <= values:
        gaps.append("缺少有效端点")
    if len({r["batch"] for r in rows}) < 2:
        gaps.append("需两批有效证据")
    return dict(
        met=not gaps,
        gaps=gaps,
        valid=len(values),
        rows=rows,
        scope="仅限已测点，不证明连续区间规律或最优性",
    )


def context(s, h):
    p = Plan.model_validate(s["plan"])
    rows = [
        dict(
            id=o.trial.id,
            batch=o.trial.batch,
            point=o.trial.point,
            role=o.trial.role,
            status=o.status,
            verdict=o.verdict,
            metrics=o.metrics,
            note=o.message,
        )
        for o in h
    ]
    cost = MODELS[p.spec.kind].cost
    return dict(
        task=s["task"],
        approved=s["plan"],
        verification=coverage(p, h),
        cost_per_point=cost,
        remaining_trials=s["budget"]["trials"] - len(h),
        remaining_calls=s["budget"]["calls"] - s["calls"],
        remaining_seconds=max(0, s["budget"]["seconds"] - s["elapsed"]),
        alerts=s.get("alerts", [])[-8:],
        batch=s["batches"][-1],
        observations=rows,
        corrections=s["feedback"][-3:],
        skipped=s["skipped"][-10:],
        answered=s["answers"][-2:],
        memory=dict(
            last_assessment=s["reviews"][-1]["assessment"] if s["reviews"] else None,
            current=[x for x in rows if x["batch"] == s["batch"]],
        ),
    )


def validate(d, h, p):
    validate_evidence(d, h)
    info = coverage(p, h)
    if d.action == "finish" and not info["met"]:
        raise ValueError("验收缺口 · " + "、".join(info["gaps"]))
    if d.action == "continue" and info["met"]:
        raise ValueError("已满足探索覆盖条件，请给出局部结论")
