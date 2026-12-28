from PySide6.QtWidgets import QComboBox, QFormLayout, QHBoxLayout, QWidget

from aceagent.core.capabilities import MODELS, TASKS
from aceagent.ui.tools import manage
from aceagent.ui.widgets import browser, button, card, edit, label, panel, row, spin


def task_view(w):
    page = QWidget()
    shell = QHBoxLayout(page)
    shell.setContentsMargins(0, 0, 0, 0)
    shell.setSpacing(16)
    box, layout = panel()
    shell.addWidget(box, 3)
    w.detected = label("填写方程、已知条件和研究目标后自动识别", wrap=True)
    layout.addWidget(label("模型与任务", "head"))
    layout.addWidget(w.detected)
    layout.addWidget(
        label(
            "初值方程用 t，边值方程用 x。内置 Python 模型填 inventory。探索需一个参数范围，如 k=[1,9]。",
            wrap=True,
        )
    )
    w.eq = edit(90, "dx/dt = y")
    w.cond = edit(80, "初值、时间范围、模型参数范围")
    w.goal = edit(0, "想要研究什么？希望怎样判断研究完成？")
    layout.addWidget(w.eq)
    layout.addWidget(label("已知条件与参数范围", "head"))
    layout.addWidget(w.cond)
    layout.addWidget(label("研究目标", "head"))
    layout.addWidget(w.goal, 1)
    w.analyze = button("生成实验方案 →", w.propose, "go")
    layout.addLayout(row(label("提交给已配置的模型进行规划"), None, w.analyze))
    box, layout = panel("研究预算")
    shell.addWidget(box, 2)
    f = QFormLayout()
    w.limits = {}
    for key, title, lo, hi, default in [
        ("trials", "总求解次数", 3, 500, 36),
        ("seconds", "运行时限（秒）", 5, 86400, 300),
        ("rhs", "单次右端调用", 500, 2000000, 150000),
        ("calls", "模型请求上限", 2, 40, 8),
    ]:
        sp = spin(lo, hi, default)
        f.addRow(title, sp)
        w.limits[key] = sp
    layout.addLayout(f)
    layout.addWidget(label("参考、候选和复测均计入求解额度。规划请求也占用模型额度。", wrap=True))
    w.history_source = QComboBox()
    w.history_source.addItem("不发送历史摘要", None)
    w.history_source.setMinimumContentsLength(16)
    w.history_source.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    w.history_source.currentIndexChanged.connect(w.invalidate)
    layout.addWidget(label("历史参考摘要（可选）", "head"))
    layout.addWidget(w.history_source)
    layout.addWidget(
        label(
            "选中后，规划和复审只发送该实验的结构化条件、结果和失败摘要，不发送完整数组或对话。历史资料不能计入当前验收。",
            wrap=True,
        )
    )
    w.tool_button = button("工具管理", lambda: manage(w))
    layout.addLayout(row(label("内置方法", "head"), None, w.tool_button))
    view = browser()

    def update():
        from aceagent.extensions import installed

        try:
            reg = installed(w.store.root)
            axes = w.recognized_axes
            if not axes:
                if not w.eq.toPlainText().strip() or not w.goal.toPlainText().strip():
                    w.detected.setText("等待输入 · 填写方程、已知条件和研究目标后自动识别")
                    view.setHtml(card("自动识别", "填写研究问题后，模型会判断模型、任务和可用工具。"))
                    return
                w.detected.setText("等待模型识别 · 点击生成方案后由 LLM 判断")
                view.setHtml(card("等待模型识别", "模型、任务和能力缺口将在规划请求中由 LLM 判断。"))
                return
            kind, study = axes
            w.detected.setText(f"已识别 · {MODELS[kind].label} · {TASKS[study][0]}")
            view.setHtml(
                "".join(
                    card(
                        MODELS[k].label,
                        "、".join(
                            n
                            for n in reg.catalog(k)
                            if n not in ("fd2", "residual", "trajectory", "exact", "refine3", "balance")
                        )
                        + " · "
                        + str(MODELS[k].cost)
                        + " 次计算 / 探索点",
                    )
                    for k in (kind,)
                )
            )
        except ValueError as exc:
            if not w.eq.toPlainText().strip() or not w.goal.toPlainText().strip():
                w.detected.setText("等待输入 · 填写方程、已知条件和研究目标后自动识别")
                view.setHtml(card("自动识别", "填写研究问题后，程序会检查模型、任务和可用工具。"))
            else:
                w.detected.setText("等待模型判断 · " + str(exc)[:180])
                view.setHtml(card("能力缺口", str(exc)))

    w.update_tools = update
    update()
    layout.addWidget(view, 1)
    for ed in [w.eq, w.cond, w.goal]:
        ed.textChanged.connect(w.changed_task)
        ed.textChanged.connect(update)
    for sp in w.limits.values():
        sp.valueChanged.connect(w.invalidate)
    return page
