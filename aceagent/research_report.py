"""桌面、HTML 和 Markdown 共享同一份报告内容。数据来自保存的试验，模型解释另列。"""

from collections import defaultdict
from html import escape
from statistics import median

from aceagent.contracts import Observation
from aceagent.runtime.acceptance import summary as acceptance_summary

DEFINITION = "最大尺度化偏差 = max |候选值 − 主参考值| / (1 + |主参考值|)。先逐点计算比值，再对所有状态和网格时刻取最大值。"
LIMIT = "它衡量两个数值解在采样点上的一致性。参考解也有误差，两者可能一起偏离真实解，不能据此证明真实误差上界。"


def point_text(items):
    return "，".join(f"{name}={val:g}" for name, val in items) or "无参数"


def number(x):
    return "—" if x is None else f"{x:.3g}"


def usage(o):
    if not o.calls and o.status in {"interrupted", "timeout"}:
        return "未知"
    return str(o.calls)


def comparisons(history):
    groups = defaultdict(lambda: defaultdict(list))
    for o in history:
        t = o.trial
        if t.role != "reference":
            groups[tuple(sorted(t.point.items()))][t.method, t.rtol].append(o)
    overview = []
    rows = []
    for point, configs in sorted(groups.items()):
        times = []
        calls = []
        name = point_text(point)
        for (method, rtol), items in sorted(configs.items()):
            good = [o for o in items if o.verdict == "pass" and o.status == "complete"]
            measured = [o.elapsed * 1000 for o in good if o.elapsed > 0]
            elapsed = median(measured) if measured else None
            count = median(o.calls for o in good) if good else None
            peak = max((o.metrics["error"] for o in items if "error" in o.metrics), default=None)
            ids = ", ".join(o.trial.id for o in items)
            rows.append(
                [
                    name,
                    method,
                    f"{rtol:g}",
                    f"{len(good)}/{len(items)}",
                    number(peak),
                    f"{elapsed:.3f}" if elapsed is not None else "—",
                    f"{count:g}" if count is not None else "—",
                    ids,
                ]
            )
            if len(good) == len(items):
                if len(measured) == len(items):
                    times.append((elapsed, method, rtol))
                calls.append((count, method, rtol))
        if not calls:
            overview.append(f"{name}　暂无全部通过的候选配置。")
            continue

        def best(values, unit):
            if not values:
                return "计时不可用"
            x = min(v[0] for v in values)
            choices = "、".join(f"{m}（rtol={r:g}）" for v, m, r in values if v == x)
            return f"{choices} {x:.3f} ms" if unit == "ms" else f"{choices} {x:g} 次"

        if (
            len(times) == len(calls)
            and min(times)[1:] == min(calls)[1:]
            and all(sum(x[0] == min(group)[0] for x in group) == 1 for group in (times, calls))
        ):
            overview.append(
                f"{name}　{best(times, 'ms')}，实际调用 {min(calls)[0]:g} 次。"
                + ("两项均为该点最低。" if len(calls) > 1 else "仅此配置全部达标。")
            )
        else:
            overview.append(
                f"{name}　最短耗时 {best(times, 'ms')}，最少右端调用 {best(calls, 'calls')}。"
            )
    return overview, rows


def sections(s):
    from aceagent.provenance import provenance

    if s.get("domain") == "exploration":
        from aceagent.research.response_report import sections as exploration_sections

        intro, details = exploration_sections(s)
    elif s.get("domain") == "bvp_1d":
        from aceagent.extensions.mesh_report import sections as mesh_sections

        intro, details = mesh_sections(s)
    else:
        intro, details = initial_sections(s)
    return intro, details + provenance(s)


def initial_sections(s):
    task, p, b = s["task"], s["plan"], s["budget"]
    history = [Observation.model_validate(x) for x in s["observations"]]
    refs = [o for o in history if o.trial.role == "reference"]
    candidates = [o for o in history if o.trial.role != "reference"]
    passed = sum(o.verdict == "pass" for o in candidates)
    overview, rows = comparisons(history)
    headline = (
        f"{s['status']}　·　{len(overview)} 个候选参数点　·　{passed}/{len(candidates)} 次候选达标"
    )
    intro = [
        ("title", "研究问题"),
        ("lead", task["objective"]),
        ("model", task["equations"] + "\n" + (task["conditions"] or "未填写已知条件")),
        ("h", "实测结论"),
        ("badge", headline),
        ("p", "\n".join(overview) if overview else "尚无候选结果，暂不能比较。"),
        (
            "note",
            "只比较同一参数点下全部通过的配置。采用重复试验的中位数，单次计时仅供参考。未测参数点不能据此推断。",
        ),
    ]
    if rows:
        intro.extend(
            [
                ("h", "候选方法对照"),
                (
                    "table",
                    (
                        [
                            "参数点",
                            "方法",
                            "rtol",
                            "达标/试验",
                            "最大偏差",
                            "达标 ms",
                            "实际调用",
                            "试验编号",
                        ],
                        rows,
                    ),
                ),
                (
                    "note",
                    "表内最大偏差取该配置各次试验的最大尺度化偏差。耗时和调用量只统计达标试验，不含建立参考解的成本。",
                ),
            ]
        )
    intro.extend(
        [
            ("h", "如何判断达标"),
            (
                "p",
                f"在 {p['grid']} 个公共网格点比较。{p['references'][0]} 提供主参考，{p['references'][1]} 交叉核对。两者分歧须 ≤ {p['target'] / 10:g}，候选最大尺度化偏差须 ≤ {p['target']:g}。",
            ),
            ("p", DEFINITION),
            ("note", LIMIT),
            ("p", acceptance_summary(s, history)),
        ]
    )
    if s["status"] != "模型评估完成" and s.get("note"):
        intro.append(("p", s["note"]))
    known = [o for o in history if usage(o) != "未知"]
    cost = (
        f"求解 {len(history)}/{b['trials']} 次（含 {len(refs)} 次参考），剩余 {max(0, b['trials'] - len(history))} 次。"
        f"模型请求 {s['calls']}/{b['calls']} 次，剩余 {max(0, b['calls'] - s['calls'])} 次。两项额度分别计算。\n"
        f"已知右端调用 {sum(o.calls for o in known)} 次，其中参考 {sum(o.calls for o in refs)} 次。用量未知 {len(history) - len(known)} 条。"
        f"任务运行 {s['elapsed']:.2f} 秒，上限 {b['seconds']} 秒。"
    )
    intro.extend([("h", "成本与范围"), ("p", cost)])
    approved = (
        f"初值 {point_text(p['initial'].items())}　时间窗 {p['time'][0]:g} 至 {p['time'][1]:g}。\n参数范围 "
        + ("，".join(f"{k} ∈ [{a:g}, {z:g}]" for k, (a, z) in p["bounds"].items()) or "无参数")
    )
    intro.append(("p", approved + "\n候选方法 " + "、".join(p["methods"])))
    details = [
        ("title", "证据与复审"),
        ("h", "参考解核对"),
        (
            "note",
            "同一参数点的主参考与交叉参考均使用更严格的容差。分歧按第二条相对于第一条的尺度化偏差计算。",
        ),
    ]
    if refs:
        refrows = []
        for o in refs:
            t = o.trial
            verdict = {"reference": "可用", "invalid": "分歧超标"}.get(o.verdict, "未核实")
            refrows.append(
                [
                    t.id,
                    point_text(t.point.items()),
                    t.method,
                    f"{t.rtol:g}",
                    ", ".join(t.refs) or "主参考",
                    number(o.metrics.get("reference_gap")),
                    verdict,
                ]
            )
        details.append(
            ("table", (["编号", "参数点", "方法", "rtol", "对照", "参考分歧", "状态"], refrows))
        )
    if candidates:
        checks = []
        for o in candidates:
            t, m = o.trial, o.metrics
            verdict = {"pass": "通过", "miss": "超标"}.get(o.verdict, "未核实")
            checks.append(
                [
                    t.id,
                    t.method,
                    ", ".join(t.refs),
                    number(m.get("error")),
                    number(m.get("peak_t")),
                    str(int(m["outside"])) if "outside" in m else "—",
                    verdict,
                ]
            )
        details.extend(
            [
                ("h", "候选与参考的对应关系"),
                (
                    "table",
                    (["编号", "方法", "参考编号", "最大偏差", "峰值时刻", "超标点数", "判定"], checks),
                ),
            ]
        )
    if s.get("reviews"):
        details.extend(
            [
                ("h", "模型复审记录"),
                ("note", s["provider"][1] + " 的原始解释。数值、预算和达标情况以程序核算为准。"),
            ]
        )
        for r in s["reviews"]:
            a = r["assessment"]
            action = {
                "continue": "追加实验",
                "finish": "结束",
                "stop": "有限结论",
                "ask": "请求补充",
            }.get(r["action"], r["action"])
            details.extend(
                [
                    ("badge", f"第 {r['after_batch']} 批 · {action}　依据 " + ", ".join(a["evidence"])),
                    ("p", a["summary"]),
                    ("p", r["reason"]),
                ]
            )
            if a["gaps"]:
                details.append(("note", "尚未验证　" + a["gaps"]))
    events = [f"{a['elapsed']:g}s · {a['level']} · {a['message']}" for a in s.get("alerts", [])]
    events.extend(f"{x['trial']['id']} 跳过 · {x['reason']}" for x in s.get("skipped", []))
    events.extend(f"{o.trial.id} · {o.message}" for o in history if o.message)
    if events:
        details.extend([("h", "监督事件"), ("p", "\n".join(events))])
    details.extend(
        [
            ("h", "实际调用与求解器计数"),
            ("note", "预算使用实际右端调用。SciPy nfev 的统计口径可能不同。"),
        ]
    )
    if history:
        details.append(
            (
                "p",
                "\n".join(
                    f"{o.trial.id} · {o.trial.method} · 实际调用 {usage(o)} · nfev {int(o.metrics['nfev']) if 'nfev' in o.metrics else '—'}"
                    for o in history
                ),
            )
        )
    details.extend(
        [
            ("h", "实验档案"),
            (
                "note",
                s["id"]
                + "　"
                + s["environment"]
                + "\n完整授权、变更和数据见同一实验的 record.json、trials.csv 与 NPZ 轨迹文件。",
            ),
        ]
    )
    return intro, details


STYLES = {
    "title": "font-size:22px;font-weight:700;color:#132e49;margin-top:10px;margin-bottom:8px",
    "h": "font-size:17px;font-weight:700;color:#087368;margin-top:21px;margin-bottom:6px",
    "lead": "font-size:16px;color:#172e49;line-height:145%;margin-top:6px;margin-bottom:12px",
    "badge": "color:#0b655e;font-weight:600;margin:7px 0;line-height:145%",
    "note": "font-size:13px;color:#526980;line-height:148%;margin-top:6px;margin-bottom:8px",
    "p": "color:#203951;line-height:155%;margin-top:6px;margin-bottom:9px",
}


def html(blocks):
    def safe(value):
        return escape(str(value)).replace("\n", "<br>")

    parts = []
    for kind, value in blocks:
        if kind == "table":
            headers, rows = value
            parts.append('<table width="99%" cellspacing="0" cellpadding="6" style="font-size:13px">')
            for i, row in enumerate([headers, *rows]):
                bg = "#dfeeed" if not i else "#f0f5f8" if i % 2 else "#fafbfd"
                parts.append("<tr>")
                for cell in row:
                    body = safe(cell)
                    parts.append(
                        f'<td bgcolor="{bg}">' + (body if i else "<b>" + body + "</b>") + "</td>"
                    )
                parts.append("</tr>")
            parts.append("</table>")
        elif kind == "model":
            parts.append(
                '<table width="99%" cellpadding="11" cellspacing="0"><tr><td bgcolor="#eef4f8" style="line-height:160%">'
                + safe(value)
                + "</td></tr></table>"
            )
        else:
            parts.append(f'<p style="{STYLES[kind]}">{safe(value)}</p>')
    return "".join(parts)


def document(s):
    head, details = sections(s)
    return (
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>AceAgent · 计算实验报告</title>
    <style>body{background:#eff4f7;color:#203951;font:15px "Microsoft YaHei UI",sans-serif;margin:0}
    main{max-width:1040px;margin:2% auto;background:white;padding:3% 4%;border-top:5px solid #087368;overflow-x:auto}
    details{margin:28px 0}summary{font-weight:600;color:#087368;cursor:pointer}td{overflow-wrap:anywhere}
    @media print{main{padding:0;margin:0}tr{break-inside:avoid}body{background:white}}</style>
    <main><header>AceAgent　 /　计算实验报告</header>"""
        + html(head)
        + "<details open><summary>实验明细与模型解释</summary>"
        + html(details)
        + "</details></main></html>"
    )


def markdown(s):
    def plain(v):
        return escape(str(v), quote=False).replace("|", "&#124;").replace("\n", "  \n")

    lines = ["# AceAgent 计算实验报告"]
    for section in sections(s):
        for kind, value in section:
            if kind == "table":
                headers, rows = value
                lines.append(
                    "\n".join(
                        "| " + " | ".join(plain(x) for x in row) + " |"
                        for row in [headers, ["---"] * len(headers), *rows]
                    )
                )
            elif kind == "model":
                lines.append("\n".join("    " + line for line in value.splitlines()))
            else:
                prefix = {"title": "## ", "h": "### ", "badge": "**", "note": "> "}.get(kind, "")
                lines.append(prefix + plain(value) + ("**" if kind == "badge" else ""))
    return "\n\n".join(lines) + "\n"
