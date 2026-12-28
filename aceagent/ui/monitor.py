from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QWidget,
)

from aceagent.contracts import Observation
from aceagent.runtime.acceptance import summary
from aceagent.ui.widgets import browser, button, card, label, panel, row


def monitor_view(w):
    page = QWidget()
    shell = QHBoxLayout(page)
    shell.setContentsMargins(0, 0, 0, 0)
    shell.setSpacing(14)
    box, layout = panel()
    shell.addWidget(box, 3)
    w.live = label("未选择研究任务", "head", True)
    w.usage = label("", wrap=True)
    layout.addWidget(w.live)
    layout.addWidget(w.usage)
    w.telemetry = label("等待实验启动", "pill", True)
    layout.addWidget(w.telemetry)
    w.table = QTableWidget(0, 7)
    w.table.setHorizontalHeaderLabels(
        ["编号", "方法", "容差", "最大偏差", "实际调用", "耗时 ms", "验收"]
    )
    w.table.horizontalHeaderItem(3).setToolTip(
        "所有状态和采样时刻中相对主参考的最大尺度化差距。参考行显示双参考分歧，均不是真实误差。"
    )
    w.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    w.table.verticalHeader().hide()
    w.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    w.table.setSelectionBehavior(QAbstractItemView.SelectRows)
    w.table.currentCellChanged.connect(lambda r, *_: detail(w, r))
    layout.addWidget(w.table, 1)
    w.detail = label("", wrap=True)
    layout.addWidget(w.detail)
    w.pause = button("暂停", lambda: w.signal("pause"))
    w.resume_button = button("继续", w.resume, "go")
    w.stop = button("终止", lambda: w.signal("stop"))
    w.hold = button("暂缓分组", w.hold_group)
    layout.addLayout(
        row(w.pause, w.resume_button, w.hold, w.stop, None, button("研究报告 →", lambda: w.goto(3)))
    )
    box, layout = panel("监督记录")
    shell.addWidget(box, 2)
    tabs = QTabWidget()
    w.decisions = browser()
    w.events = browser()
    w.original = browser()
    w.alert_view = browser()
    tabs.addTab(w.decisions, "决策")
    tabs.addTab(w.alert_view, "验收与预警")
    tabs.addTab(w.events, "日志")
    tabs.addTab(w.original, "原方案")
    layout.addWidget(tabs)
    return page


def calls(o):
    return "未知" if o["status"] in ("interrupted", "timeout") and not o["calls"] else str(o["calls"])


def detail(w, r):
    if not w.state or r < 0 or r >= len(w.state["observations"]):
        return
    o = w.state["observations"][r]
    t = o["trial"]
    if w.state.get("domain") == "exploration":
        from aceagent.provenance import metric_text

        w.detail.setText(
            f"第 {t['batch']} 批 · {t['point']} · 前序 {', '.join(t['refs']) or '无'}\n"
            + metric_text(o["metrics"])
            + "\n"
            + o["message"]
        )
        return
    if w.state.get("domain") == "bvp_1d":
        from aceagent.provenance import metric_text

        w.detail.setText(
            f"第 {t['batch']} 批 · {int(t['point']['N'])} 个区间 · 前序网格 {', '.join(t['refs']) or '无'}\n"
            + metric_text(o["metrics"])
            + "\n"
            + o["message"]
        )
        return
    w.detail.setText(
        f"第 {t['batch']} 批 · {t['point']} · 实际调用 {calls(o)} · 前序 {t['parent'] or '无'} · 参考 {', '.join(t['refs']) or '无'}\n"
        + o["message"]
        + " ".join(f"{k}={v:.4g}" for k, v in o["metrics"].items())
    )


def render(w, s):
    obs = s["observations"]
    w.live.setText(f"{s['status']}　·　第 {s['batch']} 批")
    b = s["budget"]
    p = s.get("progress")
    phase = s.get("phase", "历史记录")
    if p:
        phase = f"{phase} · {p['id']} · 采样时已调用 {p['rhs_calls']}/{b['rhs']} 次 · 求值位置 t={p['t']:.5g}"
    elif s.get("pending"):
        phase += " · " + s["pending"]["id"]
    else:
        phase += f" · 待运行 {len(s.get('queue', []))} · 暂缓 {len(s.get('held', []))} · 跳过 {len(s.get('skipped', []))}"
    w.telemetry.setText(phase)
    w.telemetry.setToolTip(
        "求值位置可能回退，不代表积分器已接受该步。暂停中的积分状态只保留在当前进程。"
    )
    alerts = s.get("alerts", [])
    mesh = s.get("domain") == "bvp_1d"
    explore = s.get("domain") == "exploration"
    if explore:
        from aceagent.research.response_report import summary as explore_summary

        status = explore_summary(s)
    elif mesh:
        from aceagent.extensions.mesh_report import summary as mesh_summary

        status = mesh_summary(s)
    else:
        status = summary(s, [Observation.model_validate(o) for o in obs])
    w.table.setHorizontalHeaderLabels(
        ["编号", "方法", "区间数", "偏差估计", "观测阶", "耗时 ms", "验收"]
        if mesh
        else ["编号", "方法", "容差", "最大偏差", "实际调用", "耗时 ms", "验收"]
    )
    w.table.horizontalHeaderItem(3).setToolTip(
        "公共节点差 D2/3，缺少三层或阶数越界时不估计"
        if mesh
        else "全网格最大尺度化偏差，参考行显示双参考分歧"
    )
    if explore:
        param = s["plan"]["spec"]["parameter"]
        w.table.setHorizontalHeaderLabels(["编号", "方法", param, "响应", "预测", "实测−预测", "核验"])
        w.table.horizontalHeaderItem(3).setToolTip("仅通过质量检查的候选项提供响应值。")
        w.telemetry.setToolTip("单个参数点可能需要多次计算。")
    elif mesh:
        w.telemetry.setToolTip("在每一级网格的安全点处理暂停和终止。")
    w.alert_view.setHtml(
        card("结构化验收", status)
        + card(
            "监测事件",
            "\n".join(f"{a['elapsed']:g}s · {a['level']} · {a['message']}" for a in reversed(alerts))
            or "尚无预警",
        )
        + card(
            "跳过的试验",
            "\n".join(f"{x['trial']['id']} · {x['reason']}" for x in s.get("skipped", [])) or "无",
        )
    )
    w.usage.setText(
        f"求解 {len(obs)}/{b['trials']}　模型 {s['calls']}/{b['calls']}　运行 {s['elapsed']:.1f}/{b['seconds']} s\n"
        + (s["events"][-1][:100] if s["status"] == "运行中" else status.splitlines()[0][:100])
    )
    verdict = dict(
        reference="参考",
        invalid="无效",
        unverified="未核实",
        miss="超标",
        failed="失败",
        cap="调用超限",
        interrupted="中断",
        timeout="超时",
    )
    verdict["pass"] = "通过"
    if mesh:
        verdict.update(unverified="证据不足")
    old = w.table.currentRow()
    w.table.setRowCount(len(obs))
    for r, o in enumerate(obs):
        t = o["trial"]
        if explore:
            from aceagent.research.response_report import fmt

            m = o["metrics"]
            outcome = verdict[o["verdict"] if o["status"] == "complete" else o["status"]]
            for j, v in enumerate(
                [
                    t["id"],
                    t["method"],
                    fmt(t["point"][param]),
                    fmt(m.get("response")),
                    fmt(m.get("prediction")),
                    fmt(m.get("delta")),
                    outcome,
                ]
            ):
                w.table.setItem(r, j, QTableWidgetItem(v))
            continue
        error = (
            o["metrics"].get("estimate")
            if mesh
            else o["metrics"].get("error", o["metrics"].get("reference_gap"))
        )
        for j, v in enumerate(
            [
                t["id"],
                t["method"],
                str(int(t["point"]["N"])) if mesh else f"{t['rtol']:g}",
                f"{error:.4g}" if error is not None else "—",
                (f"{o['metrics']['order']:.4g}" if "order" in o["metrics"] else "—")
                if mesh
                else calls(o),
                f"{o['elapsed'] * 1000:.3f}" if o["elapsed"] > 0 else "—",
                verdict[o["verdict"] if o["status"] == "complete" else o["status"]],
            ]
        ):
            w.table.setItem(r, j, QTableWidgetItem(v))
    if obs:
        chosen = old if 0 <= old < len(obs) else len(obs) - 1
        w.table.setCurrentCell(chosen, 0)
        detail(w, chosen)
    else:
        w.detail.clear()
    log = card("当前验收" if mesh else "当前状态", status if mesh else (s["note"] or s["events"][-1]))
    if alerts and not (mesh and obs and obs[-1]["verdict"] == "pass"):
        log += card("最近监测 · " + alerts[-1]["level"], alerts[-1]["message"])
    for d in reversed(s["reviews"]):
        a = d["assessment"]
        from aceagent.provenance import evidence_text

        log += (
            card("程序事实 · " + d.get("trigger", "批末"), evidence_text(d)) if d.get("facts") else ""
        )
        if d.get("prior_expected"):
            log += card("上轮预期", d["prior_expected"])
        if d.get("hypothesis"):
            log += card("模型假设", d["hypothesis"])
        if d.get("expected"):
            log += card("下一轮预期" if d["action"] == "continue" else "模型复核", d["expected"])
        log += (
            card(f"模型解释 · 第 {d['after_batch']} 批 · " + ", ".join(a["evidence"]), a["summary"])
            + card("仍待验证", a["gaps"])
            + card("模型决定", d["reason"])
        )
    w.decisions.setHtml(log)
    w.events.setPlainText("\n\n".join(reversed(s["events"])))
    w.original.setHtml(
        card("研究目标", s["task"]["objective"])
        + card("模型", s["task"]["equations"] + "\n" + s["task"]["conditions"])
        + card("方案", s["plan"]["strategy"])
        + card("验收", s["plan"]["acceptance"])
        + card("监督", s["plan"]["supervision"])
        + card("额度", s["budget"])
        + (card("授权变更", s["approval_changes"]) if s.get("approval_changes") else "")
    )
