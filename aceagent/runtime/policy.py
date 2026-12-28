"""只有通过此处检查的批次能进入队列。这里只做校验和已批准步骤的展开。"""

from aceagent.catalog import verify_methods
from aceagent.contracts import Trial
from tools.models.ode import system
from tools.sampling.points import sample


def compile_batch(plan, batch, history, number, available, revision=1, skipped=0):
    verify_methods(plan)
    if not set(batch.methods) <= set(plan.methods) or len(batch.methods) != len(set(batch.methods)):
        raise ValueError("候选方法越权或重复")
    if not plan.rtol_range[0] <= batch.rtol <= plan.rtol_range[1]:
        raise ValueError("容差不在授权范围")
    points = sample(plan, batch)
    if len(points) * len(batch.methods) * batch.repeats > available:
        raise ValueError(f"候选超过剩余 {available} 次预算")
    queue = []
    for point in points:
        fun, y0 = system(plan, point)
        try:
            fun(plan.time[0], y0)
        except ArithmeticError as exc:
            raise ValueError("初始点方程无定义") from exc
        past = [o for o in history if o.trial.point == point]

        def add(role, method, rtol, parent="", refs=None):
            t = Trial(
                id=f"T{len(history) + skipped + len(queue) + 1:03}",
                batch=number,
                point=point,
                role=role,
                method=method,
                rtol=rtol,
                parent=parent,
                refs=refs or [],
                decision=f"D{number:03}",
                revision=revision,
            )
            queue.append(t)
            return t.id

        refs = []
        for method in plan.references:
            prev = [
                o
                for o in past
                if o.trial.role == "reference"
                and o.trial.method == method
                and o.verdict == "reference"
                and o.trial.refs == refs
            ]
            refs.append(
                prev[-1].trial.id
                if prev
                else add("reference", method, min(1e-10, plan.target / 100), refs=list(refs))
            )
        for method in batch.methods:
            earlier = [
                o.trial for o in past if o.trial.role != "reference" and o.trial.method == method
            ]
            identical = [t for t in earlier if t.rtol == batch.rtol]
            parent = (identical or earlier)[-1].id if earlier else ""
            for i in range(batch.repeats):
                current = add(
                    "repeat" if i or identical else "candidate", method, batch.rtol, parent, refs
                )
                if not i:
                    parent = current
    if len(queue) > available:
        raise ValueError(f"含参考需 {len(queue)} 次，剩余仅 {available} 次。请减小批次。")
    return queue


def validate_evidence(decision, history):
    import re

    visible = {o.trial.id: o for o in history}
    evidence = decision.assessment.evidence
    if not set(evidence) <= visible.keys():
        raise ValueError("评估引用了不存在的实验编号")
    if not any(visible[k].trial.batch == history[-1].trial.batch for k in evidence):
        raise ValueError("必须引用本批观测")
    text = "\n".join((decision.assessment.summary, decision.reason))
    for sentence in re.split("[。！？；\\n]", text):
        ids = re.findall(r"(?<![a-zA-Z0-9])T\d{3,6}(?!\d)", sentence)
        if any(key not in visible for key in ids):
            raise ValueError("文字引用不存在的编号")
        group = [visible[k] for k in ids or evidence]
        if (
            re.search("超时|timed out", sentence, re.I)
            and not re.search("未超时|没有超时|避免|可能|如果|防止|风险|担心|预计", sentence)
            and all(o.status == "complete" for o in group)
        ):
            raise ValueError("超时陈述与已完成记录矛盾，请核对程序事实")


def validate_decision(decision, history, plan):
    from aceagent.runtime.acceptance import coverage

    validate_evidence(decision, history)
    if decision.action == "finish":
        result = coverage(plan, history)
        if not result["met"]:
            raise ValueError("验收缺口 · " + "；".join(result["gaps"][:4]) + "。请补证或 stop。")
