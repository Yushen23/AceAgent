"""独立于 GUI 的新建、确认、恢复及报告入口。"""

import platform

import numpy as np
import scipy

from aceagent import __version__
from aceagent.agent.agent import Agent
from aceagent.contracts import ResearchTask
from aceagent.core.capabilities import axes, task_axes
from aceagent.extensions import domain, for_plan, installed
from aceagent.runtime.recovery import reconcile
from aceagent.store import lease

RESUMABLE = {
    "积分暂停",
    "分组已暂停",
    "已暂停",
    "等待模型",
    "待执行",
    "运行中",
    "待用户补充",
    "待复核",
    "执行异常",
}


def preview(task, plan, budget):
    return for_plan(plan).preview(task, plan, budget)


def create(store, model, task, plan, budget, calls=1, proposed=None, *, references=None):
    model.check()
    if calls >= budget.calls:
        raise ValueError("请保留复审模型调用额度")
    d = for_plan(plan)
    kind, study = axes(plan)
    if task_axes(task) != (kind, study):
        raise ValueError("研究任务与计算模型不匹配")
    if study == "exploration" and calls + 2 > budget.calls:
        raise ValueError("参数探索需要保留两次复审额度")
    reg = installed(store.root)
    pins = d.pins(reg, plan)
    queue = preview(task, plan, budget)
    d.selfcheck(reg, plan)
    before = (proposed or plan).model_dump()
    edits = {
        k: {"before": before[k], "approved": v} for k, v in plan.model_dump().items() if before[k] != v
    }
    key = store.create_id()
    store.save(
        dict(
            id=key,
            format=4,
            model_kind=kind,
            study=study,
            domain=d.NAME,
            tools=pins,
            model_options=model.config() if hasattr(model, "config") else {},
            requests=list(getattr(model, "usage", [])[-calls:]) if calls else [],
            approval_changes=edits,
            held=[],
            alerts=[],
            progress=None,
            phase="已保存",
            revision=1,
            task=task.model_dump(),
            plan=plan.model_dump(),
            budget=budget.model_dump(),
            provider=[model.endpoint, model.name],
            reference_ids=list(references.ids) if references else [],
            calls=calls,
            batches=[plan.first.model_dump()],
            batch=1,
            elapsed=0,
            observations=[],
            reviews=[],
            events=[*(references.trace if references else ()), "方案已确认"],
            feedback=[],
            skipped=[],
            answers=[],
            queue=[t.model_dump() for t in queue],
            pending=None,
            status="待执行",
            note="",
            environment=f"AceAgent {__version__} · Python {platform.python_version()} · NumPy {np.__version__} · SciPy {scipy.__version__}",
        )
    )
    return key


def run(store, key, model, answer="", callback=None, recovery="", *, reference_ids=()):
    from aceagent.report import export

    folder = store.folder(key)
    with lease(folder):
        s = store.read(key)
        model.check()
        if s["provider"] != [model.endpoint, model.name]:
            raise ValueError("请使用任务原有的模型和服务地址")
        if s["status"] not in RESUMABLE or s["format"] not in (1, 2, 3, 4):
            raise ValueError("无法继续该任务")
        if s["status"] == "待用户补充" and not answer.strip():
            raise ValueError("需要补充信息")
        if answer:
            s["answers"].append(answer[:1500])
        if s["status"] == "待复核":
            s["feedback"] = s["feedback"][-1:]
        ext = domain(s.get("domain", "ivp"))
        plan = ext.Plan.model_validate(s["plan"])
        if s["format"] == 4:
            task = ResearchTask.model_validate(s["task"])
            if task_axes(task) != axes(plan) or axes(plan) != (s["model_kind"], s["study"]):
                raise ValueError("任务、模型与已确认方案不一致")
            if s["study"] == "exploration":
                from aceagent.models.inputs import read

                if read(task, s["model_kind"]) != plan.spec:
                    raise ValueError("原始模型与已确认方案不一致")
        if not reference_ids:
            reference_ids = tuple(s.get("reference_ids", ()))
        pins = ext.pins(installed(store.root), plan)
        if s.get("tools", pins) != pins:
            raise ValueError("工具版本或依赖变化，请恢复原环境或重新规划")
        reconcile(s, recovery)
        if s.get("model_pending"):
            s["events"].append("上轮模型请求结果未知，保留已计额度")
            s["model_pending"] = False
        try:
            result = Agent(store, s, model, callback, reference_ids=reference_ids).run()
        except Exception as exc:
            result = store.read(key)
            result.update(status="执行异常", note=type(exc).__name__ + " · " + str(exc)[:220])
            store.save(result)
        export(folder, result)
        return result
