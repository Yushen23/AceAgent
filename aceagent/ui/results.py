from pathlib import Path

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtWidgets import QComboBox, QFileDialog, QTabWidget

from aceagent.research_report import document, html, markdown, sections
from aceagent.ui.widgets import browser, button, label, panel, row


def save_report(w):
    state = w.state
    path, _ = QFileDialog.getSaveFileName(
        w, "保存研究报告", f"AceAgent-{state['id']}.html", "网页报告 (*.html);;Markdown (*.md)"
    )
    if not path:
        return
    try:
        target = Path(path)
        if target.suffix.lower() not in {".md", ".html"}:
            raise ValueError("请选择 .md 或 .html 报告文件")
        text = markdown(state) if target.suffix.lower() == ".md" else document(state)
        target.write_text(text, encoding="utf8")
        w.notify("报告已保存至 " + str(target))
    except (OSError, ValueError) as exc:
        w.notify(exc)


def results_view(w):
    box, layout = panel()
    w.export = button("实验目录", w.open_folder)
    w.ask = button("追问结果", w.followup, "go")
    w.save_report = button("另存报告", lambda: save_report(w))
    layout.addLayout(row(label("结果与原始数据", "head"), None, w.export, w.save_report, w.ask))
    tabs = QTabWidget()
    layout.addWidget(tabs, 1)
    w.report = browser()
    tabs.addTab(w.report, "研究报告")
    chart, v = panel()
    w.trace = QComboBox()
    w.trace.currentIndexChanged.connect(lambda _: plot(w))
    v.addWidget(w.trace)
    w.figure = Figure(layout="constrained")
    w.canvas = FigureCanvasQTAgg(w.figure)
    v.addWidget(w.canvas)
    tabs.addTab(chart, "轨迹与偏差")
    w.comparison = Figure(layout="constrained")
    w.comparison_canvas = FigureCanvasQTAgg(w.comparison)
    tabs.addTab(w.comparison_canvas, "算法与成本")
    w.evidence = browser()
    tabs.addTab(w.evidence, "证据与复审")
    w.result_tabs = tabs
    return box


def show(w, s):
    mesh = s.get("domain") == "bvp_1d"
    w.result_tabs.setTabText(1, "节点解" if mesh else "轨迹与偏差")
    w.result_tabs.setTabText(2, "网格收敛" if mesh else "算法与成本")
    explore = s.get("domain") == "exploration"
    if explore:
        w.result_tabs.setTabText(1, "原始输出")
        w.result_tabs.setTabText(2, "响应与预测")
    head, detail = sections(s)
    w.report.setHtml(html(head))
    w.evidence.setHtml(html(detail))
    w.trace.blockSignals(True)
    w.trace.clear()
    for i, o in enumerate(s["observations"]):
        if o["file"]:
            t = o["trial"]
            if explore:
                w.trace.addItem(f"{t['id']}　{t['method']}　{t['point']}", i)
                continue
            w.trace.addItem(
                f"{t['id']}  {t['method']}  N={int(t['point']['N'])}"
                if mesh
                else f"{t['id']}　{t['method']}　{t['point']}　rtol={t['rtol']:g}",
                i,
            )
    w.trace.setCurrentIndex(w.trace.count() - 1)
    w.trace.blockSignals(False)
    plot(w)
    plot_comparison(w, s)


def plot(w):
    from tools.verification.trajectory import compare

    w.figure.clear()
    i = w.trace.currentData()
    if i is not None:
        o = w.state["observations"][i]
        t = o["trial"]
        try:
            grid, y = w.store.arrays(w.key, t["id"])
            if w.state.get("domain") == "exploration":
                kind = w.state["model_kind"]
                ax = w.figure.subplots()
                for name, series in zip(
                    {"inventory": ["Stock", "Shortage"], "ivp": ["State"], "bvp_1d": ["u(x)"]}[kind], y
                ):
                    ax.plot(grid, series, label=name)
                ax.set_xlabel({"ivp": "t", "inventory": "Day", "bvp_1d": "x"}[kind])
                ax.legend()
                ax.grid(alpha=0.2)
                w.canvas.draw_idle()
                return
            if w.state.get("domain") == "bvp_1d":
                ax = w.figure.subplots()
                ax.plot(grid, y[0], color="#08796d", label=t["id"])
                ax.set(xlabel="x", ylabel="u(x)")
                ax.legend()
                ax.grid(alpha=0.2)
                w.canvas.draw_idle()
                return
            refs = t["refs"]
            axes = w.figure.subplots(2 if refs else 1, 1, squeeze=False)
            ax = axes[0, 0]
            for name, v in zip(w.state["plan"]["rhs"], y):
                ax.plot(grid, v, label=name)
            ax.legend()
            ax.grid(alpha=0.18)
            ax.set_xlabel("t")
            if refs:
                ax = axes[1, 0]
                err = compare((grid, y), w.store.arrays(w.key, refs[0]))
                ax.plot(grid, err, color="#08796d", label=f"Scaled difference vs {refs[0]}")
                ax.axhline(
                    w.state["plan"]["target"] / (10 if t["role"] == "reference" else 1),
                    color="#c65c34",
                    ls="--",
                    label="Target",
                )
                ax.set_xlabel("t")
                ax.legend()
                ax.grid(alpha=0.18)
        except (OSError, ValueError) as exc:
            w.notify("无法读取轨迹 " + str(exc))
    w.canvas.draw_idle()


def plot_comparison(w, s):
    w.comparison.clear()
    ax = w.comparison.subplots()
    if s.get("domain") == "exploration":
        from aceagent.ui.explore import chart

        return chart(w, s, ax)
    if s.get("domain") == "bvp_1d":
        ticks = set()
        for method in s["plan"]["methods"]:
            pairs = sorted(
                (o["trial"]["point"]["N"], o["metrics"]["estimate"])
                for o in s["observations"]
                if "estimate" in o["metrics"] and o["trial"]["method"] == method
            )
            if pairs:
                x, y = zip(*pairs)
                ax.loglog(x, y, "o-", label=method)
                ticks.update(x)
        if ticks:
            ax.set_xticks(sorted(ticks), [str(int(k)) for k in sorted(ticks)])
        ax.axhline(s["plan"]["target"], ls="--", color="#99432a", label="Target")
        ax.set(xlabel="N (intervals)", ylabel="Estimated nodal deviation")
        ax.legend()
        ax.grid(alpha=0.18)
        w.comparison_canvas.draw_idle()
        return
    groups = {}
    for o in s["observations"]:
        if "error" in o["metrics"]:
            groups.setdefault(o["trial"]["method"], []).append(o)
    for method, items in groups.items():
        for i, o in enumerate(items):
            x = o["calls"]
            y = max(1e-16, o["metrics"]["error"])
            color = {
                "RK45": "#10706c",
                "BDF": "#bb5128",
                "DOP853": "#8840a6",
                "LSODA": "#ae7905",
                "Radau": "#245c9e",
            }[method]
            ax.scatter(x, y, color=color, label=method if not i else None, s=52, alpha=0.82)
            if len(s["observations"]) < 45:
                ax.annotate(
                    o["trial"]["id"], (x, y), textcoords="offset points", xytext=(5, 4), fontsize=8
                )
    ax.axhline(s["plan"]["target"], ls="--", color="#99432a", label="Target")
    ax.set_xlabel("Right-hand side calls")
    ax.set_ylabel("Peak scaled deviation (floor 1e-16)")
    ax.set_yscale("log")
    ax.grid(alpha=0.18)
    ax.legend()
    w.comparison_canvas.draw_idle()
