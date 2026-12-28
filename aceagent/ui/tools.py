"""本地可信工具的启停。仅改变当前工作区的可用集合。"""

import json

from PySide6.QtWidgets import QCheckBox, QDialog, QScrollArea, QVBoxLayout, QWidget

from aceagent.extensions import installed
from aceagent.ui.widgets import button, label


def manage(w):
    try:
        r = installed(w.store.root)
    except ValueError as exc:
        return w.notify(exc)
    d = QDialog(w)
    d.setWindowTitle("实验工具管理")
    view = QVBoxLayout(d)
    view.addWidget(label("停用会在下一次调度时暂停依赖该工具的任务。恢复原设置后可继续。", wrap=True))
    area = QScrollArea()
    area.setWidgetResizable(True)
    content = QWidget()
    fields = QVBoxLayout(content)
    area.setWidget(content)
    view.addWidget(area)
    d.resize(550, 570)
    flags = {}
    for group, title in [
        ("ivp", "初值问题"),
        ("bvp_1d", "边值问题"),
        ("inventory", "库存仿真"),
        ("metrics", "响应指标"),
    ]:
        fields.addWidget(label(title, "head"))
        for key, t in r.items.items():
            if t.group != group:
                continue
            field = QCheckBox(f"{key}  ·  {t.description}  /  v{t.version}")
            field.setChecked(key not in r.disabled)
            fields.addWidget(field)
            flags[key] = field

    def save():
        disabled = [key for key, item in flags.items() if not item.isChecked()]
        path = w.store.root / "disabled-tools.json"
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(disabled), encoding="utf8")
            tmp.replace(path)
        except OSError as exc:
            w.notify(exc)
            return
        w.invalidate()
        w.update_tools()
        w.notify("工具目录已更新，请重新生成方案。")
        d.accept()

    view.addWidget(button("应用设置", save, "go"))
    d.exec()
