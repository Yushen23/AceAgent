"""同一份响应报告供三种计算模型使用。"""

from aceagent.contracts import Observation
from aceagent.core.capabilities import MODELS
from aceagent.core.metrics import LABELS

from .exploration import Plan, coverage


def evaluate(s):
    p = Plan.model_validate(s["plan"])
    h = [Observation.model_validate(o) for o in s["observations"]]
    return p, coverage(p, h)


def summary(s):
    p, info = evaluate(s)
    state = "已满足覆盖条件" if info["met"] else "待补证 · " + "、".join(info["gaps"])
    return f"{LABELS[p.metric]} · {info['valid']} 个有效点 · {state}"


def fmt(v):
    return "—" if v is None else f"{v:.7g}"


def sections(s):
    p, info = evaluate(s)
    rows = info["rows"]
    task = s["task"]
    name = p.spec.parameter
    head = [
        ("title", MODELS[p.spec.kind].label + " · 参数探索"),
        ("h", "研究问题"),
        ("lead", task["objective"]),
        ("p", task["equations"] + "\n" + task["conditions"]),
        ("h", "有效响应"),
        ("lead", summary(s)),
    ]
    if rows:
        lo = min(rows, key=lambda r: r["value"])
        hi = max(rows, key=lambda r: r["value"])
        head.append(
            (
                "p",
                f"在有效点中，最小响应 {fmt(lo['value'])}（{name}={fmt(lo['parameter'])}，{lo['id']}），最大响应 {fmt(hi['value'])}（{name}={fmt(hi['parameter'])}，{hi['id']}）。",
            )
        )
        head.append(
            (
                "table",
                (
                    ["试验", "批次", name, LABELS[p.metric], "模型预测", "实测 − 预测"],
                    [
                        [
                            r["id"],
                            r["batch"],
                            fmt(r["parameter"]),
                            fmt(r["value"]),
                            fmt(r["prediction"]),
                            fmt(r["delta"]),
                        ]
                        for r in rows
                    ],
                ),
            )
        )
        diffs = [r for r in rows if r["delta"] is not None]
        if diffs:
            r = max(diffs, key=lambda row: abs(row["delta"]))
            head.append(
                (
                    "p",
                    f"预测偏离最大的是 {r['id']}（{name}={fmt(r['parameter'])}），预测 {fmt(r['prediction'])}，实测 {fmt(r['value'])}，相差 {fmt(abs(r['delta']))}。",
                )
            )
    head.append(("note", info["scope"] + "。模型预测只用于核对假设，不参与数值验收。"))
    head.extend(
        [
            ("h", "计算与验收"),
            ("p", quality(p)),
            (
                "note",
                f"{s['status']} · 计算 {len(s['observations'])} 次 · 模型请求 {s['calls']} 次。"
                + p.acceptance,
            ),
        ]
    )
    details = [
        ("h", "授权与研究记录"),
        ("p", f"{name} ∈ [{p.bounds[0]:g}, {p.bounds[1]:g}] · 最少 {p.minimum} 个有效点 · {p.method}"),
        ("note", s["environment"]),
        ("h", "规划与监督"),
        ("model", p.strategy + "\n" + p.supervision),
    ]
    if s.get("approval_changes"):
        details.append(("p", "调整项 · " + ", ".join(s["approval_changes"])))
    for r in s["reviews"]:
        a = r["assessment"]
        if r.get("prior_expected"):
            details.append(("p", "上轮预期 · " + r["prior_expected"]))
        details.extend(
            [
                ("badge", f"第 {r['after_batch']} 批 · 模型解释 · " + ", ".join(a["evidence"])),
                ("model", a["summary"] + "\n" + r["reason"]),
                ("note", a["gaps"]),
            ]
        )
    records = []
    for o in s["observations"]:
        t = o["trial"]
        records.append(
            [
                t["id"],
                fmt(t["point"][name]),
                t["method"],
                ", ".join(t["refs"]) or "—",
                o["verdict"] if o["status"] == "complete" else o["status"],
                o["message"],
            ]
        )
    if records:
        details.append(("table", (["编号", name, "工具", "依赖", "状态", "说明"], records)))
    for row in s.get("skipped", []):
        details.append(("note", row["trial"]["id"] + " · " + row["reason"]))
    details.append(("note", s["note"]))
    return head, details


def quality(p):
    if p.spec.kind == "ivp":
        return f"{p.method} 使用 rtol={p.rtol:g}，对照 {'、'.join(p.references)}。在 {p.grid} 个时刻的最大尺度化偏差 ≤ {p.target:g}，双参考分歧 ≤ {p.target / 10:g}。参考解也有数值误差。"
    if p.spec.kind == "bvp_1d":
        return f"{p.method} 每点独立求解 {p.grid // 4}、{p.grid // 2}、{p.grid} 区间网格。观测阶 1.8 至 2.2，节点偏差估计 ≤ {p.target:g}。依赖光滑性与分辨率假设，不保证连续误差界。"
    return "初始库存为零，每日先补货再满足需求，未满足的需求不结转，数量可为实数。逐日检查非负性、供需互斥及物料平衡。"
