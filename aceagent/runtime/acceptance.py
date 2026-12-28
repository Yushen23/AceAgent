"""在相同参数点比较不同候选方法。验收只引用已提交的有效数值证据。"""

from collections import defaultdict


def rules(c):
    return (
        f"同点实测至少 {c.min_methods} 种，达标至少 {c.min_passing} 种。"
        f"必测方法 {', '.join(c.required_methods) or '不限'}，首批基线 {c.baseline or '不限'}。"
        f"必测点 {c.required_points or '任一完整参数点'}。"
    )


def coverage(plan, history):
    c = plan.coverage
    groups = defaultdict(list)
    gaps = []
    valid = []
    for o in history:
        t = o.trial
        if t.role != "reference" and o.status == "complete" and o.verdict in ("pass", "miss"):
            groups[tuple(sorted(t.point.items()))].append(o)
            valid.append(o)
    if c.baseline and not any(o.trial.batch == 1 and o.trial.method == c.baseline for o in valid):
        gaps.append("缺少首批基线 " + c.baseline)
    targets = [tuple(sorted(p.items())) for p in c.required_points] or list(groups) or [()]
    rows = []
    for key in targets:
        items = groups[key]
        tested = sorted({o.trial.method for o in items})
        passed = sorted({o.trial.method for o in items if o.verdict == "pass"})
        missing = sorted(set(c.required_methods) - set(tested))
        needs = []
        if len(tested) < c.min_methods:
            needs.append(f"实测 {len(tested)}/{c.min_methods} 种")
        if len(passed) < c.min_passing:
            needs.append(f"达标 {len(passed)}/{c.min_passing} 种")
        if missing:
            needs.append("缺 " + ", ".join(missing))
        rows.append(
            dict(
                point=dict(key),
                tested=tested,
                passed=passed,
                needs=needs,
                evidence=[o.trial.id for o in items],
            )
        )
    ok = sum(not r["needs"] for r in rows)
    if not ok or c.required_points:
        gaps.extend(
            f"{r['point'] or '同一参数点'} · {', '.join(r['needs'])}" for r in rows if r["needs"]
        )
    return dict(met=not gaps, gaps=gaps, points=rows, covered=ok, required=len(c.required_points) or 1)


def summary(state, history):
    from aceagent.contracts import ExperimentPlan

    if "coverage" not in state["plan"]:
        return "旧版方案未记录结构化验收，保留原判定。"
    plan = ExperimentPlan.model_validate(state["plan"])
    info = coverage(plan, history)
    label = "已满足数值覆盖条件" if info["met"] else "尚缺证据 · " + "；".join(info["gaps"][:5])
    return label + "\n" + rules(plan.coverage)
