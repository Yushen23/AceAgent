"""跨模型探索的方案编辑与报告图表。"""

from PySide6.QtWidgets import QComboBox, QFormLayout, QLineEdit, QWidget

from aceagent.core.capabilities import MODELS
from aceagent.core.metrics import LABELS
from aceagent.extensions import installed
from aceagent.models.sampling import references
from aceagent.research.exploration import Plan, catalog_for
from aceagent.research.response_report import evaluate, quality
from aceagent.ui.widgets import card, label


def panel(w):
    widget = QWidget()
    form = QFormLayout(widget)
    w.study_form = form
    w.study_fields = {}
    for key, title in [
        ("method", "求解方法"),
        ("metric", "响应指标"),
        ("bounds", "参数区间"),
        ("minimum", "最少有效点"),
        ("points", "首批参数点"),
        ("grid", "计算网格"),
        ("target", "数值偏差上限"),
        ("rtol", "候选容差"),
    ]:
        if key in ("method", "metric"):
            field = QComboBox()
            field.activated.connect(w.dirty)
            field.activated.connect(w.validate)
        else:
            field = QLineEdit()
            field.textEdited.connect(w.dirty)
            field.editingFinished.connect(w.validate)
        w.study_fields[key] = field
        form.addRow(title, field)
    form.addRow(
        label(
            "区间和首批参数点均用英文逗号分隔。首批含两个端点，至少留一个有效点由模型复审后追加。",
            wrap=True,
        )
    )
    return widget


def populate(w, p):
    kind = p.spec.kind
    tools = catalog_for(installed(w.store.root), kind)
    for key, field in w.study_fields.items():
        w.study_form.setRowVisible(
            field,
            not (
                (kind == "inventory" and key in {"grid", "target"}) or (key == "rtol" and kind != "ivp")
            ),
        )
        if key in ("method", "metric"):
            field.clear()
            for name, description in tools[key + "s"].items():
                field.addItem(name if key == "method" else description, name)
            field.setCurrentIndex(field.findData(getattr(p, key)))
        elif key in ("bounds", "points"):
            field.setText(", ".join(str(x) for x in (p.bounds if key == "bounds" else p.first.points)))
        else:
            field.setText(str(getattr(p, key)))
    w.study_form.labelForField(w.study_fields["grid"]).setText(
        "最细网格区间数" if kind == "bvp_1d" else "时间采样点数"
    )


def values(w):
    return {
        k: (v.currentData() if isinstance(v, QComboBox) else v.text().strip())
        for k, v in w.study_fields.items()
    }


def edited(w):
    data = w.draft.model_dump()
    fields = values(w)

    def numbers(text):
        return [float(x) for x in text.replace("，", ",").split(",")]

    points = numbers(fields["points"])
    data.update(
        method=fields["method"],
        metric=fields["metric"],
        minimum=int(fields["minimum"]),
        bounds=numbers(fields["bounds"]),
        grid=int(fields["grid"]),
        rtol=float(fields["rtol"]),
        target=float(fields["target"]),
    )
    data["first"]["points"] = points
    if points != w.draft.first.points or data["metric"] != w.draft.metric:
        data["first"]["predictions"] = []
    if w.draft.spec.kind == "ivp":
        names = catalog_for(installed(w.store.root), "ivp")["methods"]
        data["references"] = references(names, fields["method"])
    return Plan.model_validate(data)


def describe(w, p, queue, diff):
    kind = p.spec.kind
    meta = MODELS[kind]
    if w.budget().calls - w.planning < 2:
        raise ValueError("需要保留两次模型复审额度")
    w.cost.setText(
        f"首批 {len(p.first.points)} 个参数点，共 {len(queue)} 次计算。最少需 {meta.cost * p.minimum} 次，已授权 {w.budget().trials} 次。"
    )
    w.scheme.setHtml(
        card(meta.label + " · 参数探索", w.task().equations + "\n" + w.task().conditions)
        + card(
            "响应与验收",
            f"{p.spec.parameter} ∈ [{p.bounds[0]:g}, {p.bounds[1]:g}] → {LABELS[p.metric]}，至少 {p.minimum} 个不同有效点。"
            + p.acceptance,
        )
        + card("计算与质量检查", quality(p))
        + card("模型方案", p.strategy + "\n" + p.first.purpose)
        + card("监督与假设", p.supervision + " 追加时模型逐点给出预测，程序核对实测差值。")
        + (card("批准前修改", "\n".join(diff)) if diff else "")
    )


def chart(w, s, ax):
    p, info = evaluate(s)
    rows = info["rows"]
    for batch in sorted({r["batch"] for r in rows}):
        points = [r for r in rows if r["batch"] == batch]
        ax.scatter(
            [r["parameter"] for r in points], [r["value"] for r in points], label=f"Batch {batch}", s=48
        )
    forecasts = [r for r in rows if r["prediction"] is not None]
    if forecasts:
        ax.scatter(
            [r["parameter"] for r in forecasts],
            [r["prediction"] for r in forecasts],
            marker="x",
            color="#be582c",
            label="Prediction",
            s=60,
        )
        for r in forecasts:
            ax.plot([r["parameter"]] * 2, [r["value"], r["prediction"]], ":", color="#be582c")
    if len(rows) <= 18:
        for r in rows:
            ax.annotate(
                r["id"],
                (r["parameter"], r["value"]),
                textcoords="offset points",
                xytext=(4, 6),
                fontsize=8,
            )
    ax.set(xlabel=p.spec.parameter, ylabel=p.metric)
    if rows:
        ax.legend()
    ax.grid(alpha=0.2)
    w.comparison_canvas.draw_idle()
