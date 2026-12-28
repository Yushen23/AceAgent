"""边值实验章节。数值结论只从程序观测生成。"""

from aceagent.contracts import Observation

from .mesh import Plan, coverage


def summary(s):
    result = coverage(
        Plan.model_validate(s["plan"]), [Observation.model_validate(o) for o in s["observations"]]
    )
    if result["met"]:
        return f"已测网格中最小达标区间数 N = {result['first_N']}，仅满足节点估计条件。"
    return "未获得达标网格。需有三层有效观测和符合门槛的估计。"


def sections(s):
    task = s["task"]
    plan = s["plan"]
    rows = []
    for o in s["observations"]:
        t = o["trial"]
        m = o["metrics"]

        def show(key):
            return f"{m[key]:.6g}" if key in m else "—"

        outcome = {"pass": "估计达标", "miss": "超标", "unverified": "证据不足"}.get(
            o["verdict"], "无效"
        )
        rows.append(
            [
                t["id"],
                t["method"],
                int(t["point"]["N"]),
                show("residual"),
                show("order"),
                show("estimate"),
                show("node_error"),
                outcome if o["status"] == "complete" else o["status"],
            ]
        )
    columns = ["编号", "方法", "N", "代数残差", "观测阶", "偏差估计", "解析节点差", "判断"]
    if "exact" not in s.get("tools", {}):
        columns.pop(-2)
        for row in rows:
            row.pop(-2)
    head = [
        ("title", "一维边值问题 · 网格加密实验"),
        ("h", "研究问题"),
        ("lead", task["objective"]),
        ("p", task["equations"] + "\n" + task["conditions"]),
        ("h", "实测结论"),
        ("lead", summary(s)),
        (
            "note",
            f"{s['status']} · 目标 ≤ {plan['target']:g} · 求解 {len(rows)} 次 · 模型请求 {s['calls']} 次",
        ),
        ("h", "网格与证据"),
        (
            "table",
            (columns, rows),
        ),
        ("h", "如何理解估计"),
        (
            "p",
            "N 为区间数。先在相邻两级的公共节点计算最大绝对差 D1、D2，再取 log2(D1/D2) 估计收敛阶。只有阶数在 1.8 至 2.2 且差值可分辨时，才使用二阶近似 D2/3。",
        ),
        (
            "note",
            "假设解足够光滑，且采样已分辨主要变化。代数残差仅检查线性系统，节点估计不保证连续区间误差，不能排除网格间振荡。若有解析节点对照，另要求实测差达标。",
        ),
    ]
    details = [
        ("h", "授权与执行"),
        (
            "p",
            f"方法 {', '.join(plan['methods'])} · 区间数 {plan['start']} 至 {plan['limit']} · 逐级倍增",
        ),
        ("note", s["environment"]),
        (
            "p",
            "\n".join(
                o["trial"]["id"]
                + " ← "
                + (", ".join(o["trial"]["refs"]) or "原问题")
                + " · "
                + o["message"]
                for o in s["observations"]
            ),
        ),
    ]
    for r in s["reviews"]:
        details.extend(
            [
                (
                    "badge",
                    f"第 {r['after_batch']} 批 · 模型解释 · " + ", ".join(r["assessment"]["evidence"]),
                ),
                ("model", r["assessment"]["summary"] + "\n" + r["reason"]),
                ("note", r["assessment"]["gaps"]),
            ]
        )
    for row in s["skipped"]:
        details.append(("note", row["trial"]["id"] + " " + row["reason"]))
    details.append(("note", "运行信息 · " + s["note"]))
    return head, details
