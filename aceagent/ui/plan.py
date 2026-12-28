import json

from PySide6.QtWidgets import QFormLayout, QHBoxLayout, QLineEdit, QTabWidget, QWidget

from aceagent.catalog import SAMPLERS
from aceagent.contracts import ExperimentPlan
from aceagent.runtime.acceptance import rules
from aceagent.service import preview
from aceagent.ui import explore
from aceagent.ui.widgets import browser, button, card, edit, label, panel, row, spin


def plan_view(w):
    page = QWidget()
    shell = QHBoxLayout(page)
    shell.setContentsMargins(0, 0, 0, 0)
    shell.setSpacing(16)
    box, layout = panel("研究设计与验收")
    shell.addWidget(box, 5)
    w.scheme = browser()
    w.scheme.setPlainText("请先填写研究任务并生成方案。")
    layout.addWidget(w.scheme)
    w.discuss = edit(72, "给模型提出修改意见，例如先在两个参数点试算")
    w.rethink = button("讨论并重新规划", w.propose)
    layout.addWidget(w.discuss)
    layout.addLayout(row(None, w.rethink))
    box, layout = panel("修改授权与首批实验")
    shell.addWidget(box, 6)
    tabs = QTabWidget()
    w.plan_tabs = tabs
    layout.addWidget(tabs, 1)
    body = QWidget()
    form = QFormLayout(body)
    w.fields = {}
    for key, name in [
        ("initial", "初值"),
        ("time", "时间窗"),
        ("bounds", "参数范围"),
        ("methods", "允许方法"),
        ("references", "参考方法"),
        ("rtol_range", "容差范围"),
        ("target", "偏差上限"),
        ("grid", "网格点数"),
    ]:
        item = QLineEdit()
        form.addRow(name, item)
        item.editingFinished.connect(w.validate)
        item.textEdited.connect(w.dirty)
        w.fields[key] = item
    form.addRow(label("按 JSON 格式修改。只留一个允许方法即可锁定，参考方法仍参与复核。", wrap=True))
    tabs.addTab(body, "参数与权限")
    coverage = QWidget()
    checks = QFormLayout(coverage)
    w.checks = {}
    for key, name in [
        ("min_methods", "至少实测方法数"),
        ("min_passing", "至少达标方法数"),
        ("baseline", "首批基线"),
        ("required_methods", "必测方法"),
        ("required_points", "必测参数点"),
    ]:
        if key.startswith("min_"):
            item = spin(1, 5, 1)
            item.valueChanged.connect(w.dirty)
        else:
            item = QLineEdit()
            item.textEdited.connect(w.dirty)
        item.editingFinished.connect(w.validate)
        checks.addRow(name, item)
        w.checks[key] = item
    w.checks["baseline"].setPlaceholderText("可留空，例如 RK45")
    checks.addRow(
        label(
            "每个必测点分别核对。无指定点时，任一参数点满足即可。参考不计入，重复方法只算一次。超标算实测，失败不计。",
            wrap=True,
        )
    )
    checks.addRow(
        label(
            '方法和参数点填写 JSON 数组，例如 ["RK45","BDF"] 和 [{"k":1},{"k":2}]。不限时填 []。',
            wrap=True,
        )
    )
    tabs.addTab(coverage, "验收条件")
    w.batch = edit(0)
    w.batch.textChanged.connect(w.dirty)
    tabs.addTab(w.batch, "首批 JSON")
    help_view = browser()
    help_view.setHtml(
        card(
            "首批说明",
            "methods 填允许的算法子集，rtol 必须在范围内。可用 repeats 设置复测次数。显式点使用 points，其他采样填写 n 和可选 ranges。",
        )
        + "".join(card(k, v) for k, v in SAMPLERS.items())
    )
    tabs.addTab(help_view, "采样说明")
    editor = QWidget()
    mesh = QFormLayout(editor)
    w.mesh_fields = {}
    for key, title in [
        ("methods", "允许方法"),
        ("solver", "首批方法"),
        ("start", "起始区间数"),
        ("limit", "区间数上限"),
        ("target", "偏差估计上限"),
    ]:
        field = QLineEdit()
        field.textEdited.connect(w.dirty)
        field.editingFinished.connect(w.validate)
        mesh.addRow(title, field)
        w.mesh_fields[key] = field
    mesh.addRow(
        label(
            "允许方法用英文逗号分隔。首批自动使用起始区间数、两倍和四倍。换方法后重新建立三层对照。",
            wrap=True,
        )
    )
    tabs.addTab(editor, "边值授权与网格")
    tabs.setTabVisible(4, False)
    tabs.addTab(explore.panel(w), "参数与响应")
    tabs.setTabVisible(5, False)
    w.cost = label("等待方案", wrap=True)
    layout.addWidget(w.cost)
    w.approve = button("批准并运行", w.submit, "go")
    layout.addLayout(row(button("核对修改", w.validate), None, w.approve))
    return page


def show_plan(w, p):
    w.draft = p
    mesh = getattr(p, "domain", "") == "bvp_1d"
    exploration = getattr(p, "domain", "") == "exploration"
    w.plan_tabs.setTabVisible(5, exploration)
    w.plan_tabs.setTabVisible(4, mesh)
    for i in range(4):
        w.plan_tabs.setTabVisible(i, not mesh and not exploration)
    if exploration:
        w.plan_tabs.setCurrentIndex(5)
        explore.populate(w, p)
        w.validate()
        w.goto(1)
        return
    w.plan_tabs.setCurrentIndex(4 if mesh else 0)
    if mesh:
        for k, ed in w.mesh_fields.items():
            ed.setText(
                ", ".join(p.methods)
                if k == "methods"
                else p.first.method
                if k == "solver"
                else str(getattr(p, k))
            )
        w.validate()
        w.goto(1)
        return
    for k, field in w.fields.items():
        field.setText(json.dumps(getattr(p, k), ensure_ascii=False))
    for k, field in w.checks.items():
        val = getattr(p.coverage, k)
        if k.startswith("min_"):
            field.setValue(val)
        else:
            field.setText(val if k == "baseline" else json.dumps(val, ensure_ascii=False))
    w.batch.setPlainText(p.first.model_dump_json(indent=2))
    w.validate()
    w.goto(1)


def edited(w):
    if not w.draft:
        raise ValueError("请先生成方案")
    if getattr(w.draft, "domain", "") == "exploration":
        p = explore.edited(w)
        return p, preview(w.task(), p, w.budget())
    obj = w.draft.model_dump()
    if obj.get("domain") == "bvp_1d":
        from aceagent.extensions.mesh import Plan

        values = {k: ed.text().strip() for k, ed in w.mesh_fields.items()}
        n = int(values["start"])
        obj.update(
            methods=[x.strip() for x in values["methods"].replace("，", ",").split(",")],
            start=n,
            limit=int(values["limit"]),
            target=float(values["target"]),
        )
        obj["first"].update(method=values["solver"], levels=[n, 2 * n, 4 * n])
        p = Plan.model_validate(obj)
        return p, preview(w.task(), p, w.budget())
    for k, ed in w.fields.items():
        obj[k] = json.loads(ed.text())
    for k, ed in w.checks.items():
        obj["coverage"][k] = (
            ed.value()
            if k.startswith("min_")
            else (ed.text().strip() if k == "baseline" else json.loads(ed.text()))
        )
    obj["first"] = json.loads(w.batch.toPlainText())
    p = ExperimentPlan.model_validate(obj)
    todo = preview(w.task(), p, w.budget())
    return p, todo


def describe(w, p, queue):
    original = w.draft.model_dump()
    diff = [f"{k}　{original[k]} → {v}" for k, v in p.model_dump().items() if v != original[k]]
    from aceagent.extensions import for_plan, installed

    reg = installed(w.store.root)
    tools = for_plan(p).pins(reg, p)
    if getattr(p, "domain", "") == "exploration":
        return explore.describe(w, p, queue, diff)
    if getattr(p, "domain", "") == "bvp_1d":
        w.cost.setText(f"首批 3 次求解 · 剩余 {w.budget().trials - 3} 次 · 规划请求 {w.planning} 次")
        w.scheme.setHtml(
            card("一维边值问题 · 网格加密", w.task().equations + "\n" + w.task().conditions)
            + card(
                "工具链",
                f"中心差分 → {p.first.method} → 残差检查 → 三层收敛验证"
                + (" → 解析对照" if "exact" in tools else ""),
            )
            + card("首批区间数", str(p.first.levels) + " · " + p.first.purpose)
            + card(
                "程序验收",
                f"目标 ≤ {p.target:g}。"
                + p.acceptance
                + " 估计采用相邻两层公共节点最大差的三分之一，仅在二阶渐近假设下适用。",
            )
            + card("模型建议 · 以授权值为准", p.strategy)
            + card("复审", p.supervision + " 达标、收敛异常或求解失败时提前复审。")
            + (card("修改记录", "\n".join(diff)) if diff else "")
        )
        return
    n = sum(t.role == "reference" for t in queue)
    w.cost.setText(
        f"首批 {len(queue)} 次，含 {n} 次参考。剩余 {w.budget().trials - len(queue)} 次。已规划请求 {w.planning} 次。"
    )
    w.scheme.setHtml(
        card("程序验收条件", rules(p.coverage))
        + (card("相对模型建议的变更", "\n".join(diff)) if diff else "")
        + card("模型建议 · 以右侧授权值为准", p.strategy)
        + card(
            "实际工具链",
            f"{p.first.sampling} 采样 → {' + '.join(p.references)} 参考 → {', '.join(p.first.methods)} → 全网格复核 → 模型评估",
        )
        + card(
            "偏差如何计算",
            "主参考 "
            + p.references[0]
            + "，交叉核对 "
            + p.references[1]
            + "。逐点计算 |候选值 − 主参考值| / (1 + |主参考值|)，再取所有变量和时刻的最大值。参考一致也不能证明真实误差。",
        )
        + card("首批目的", p.first.purpose)
        + card("监督与调整", p.supervision + "\n参考冲突或连续失败触发提前复审，常规批次末统一复审。")
        + card("验收", p.acceptance + f"\n程序执行阈值 ≤ {p.target:g}，参考分歧 ≤ {p.target / 10:g}。")
        + card(
            "已展开的首批调用", "\n".join(f"{t.id}　{t.method}　{t.point}　{t.rtol:g}" for t in queue)
        )
    )
