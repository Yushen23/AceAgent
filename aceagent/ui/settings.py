import json

from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QFormLayout, QLineEdit

from aceagent.llm import Model
from aceagent.ui.widgets import button, label


def load(store):
    try:
        data = json.loads((store.root / "model.json").read_text(encoding="utf8"))
        return Model(
            data["endpoint"],
            data["name"],
            thinking=data.get("thinking", "default"),
            json_mode=data.get("json_mode", False),
        )
    except (OSError, ValueError, TypeError, KeyError):
        return Model()


def settings(w):
    d = QDialog(w)
    d.setWindowTitle("模型连接 · OpenAI 兼容接口")
    d.resize(480, 300)
    f = QFormLayout(d)
    base = QLineEdit(w.model.endpoint)
    name = QLineEdit(w.model.name)
    key = QLineEdit(w.model.key)
    key.setEchoMode(QLineEdit.Password)
    f.addRow("服务地址", base)
    f.addRow("模型名称", name)
    f.addRow("API Key", key)
    mode = QComboBox()
    for title, value in [
        ("服务商默认", "default"),
        ("关闭", "off"),
        ("低", "low"),
        ("高", "high"),
        ("最高", "max"),
    ]:
        mode.addItem(title, value)
    mode.setCurrentIndex(max(0, mode.findData(w.model.thinking)))
    f.addRow("推理强度（DeepSeek）", mode)
    structured = QCheckBox("请求 JSON 格式（需服务商支持）")
    structured.setChecked(w.model.json_mode)
    f.addRow(structured)
    note = label(
        "自动追加 /chat/completions。密钥只在本次会话使用，留空可断开。模型会收到任务、方案及计算摘要。请使用可信服务。",
        wrap=True,
    )
    f.addRow(note)

    def save():
        m = Model(
            base.text().strip(),
            name.text().strip(),
            key.text().strip(),
            thinking=mode.currentData(),
            json_mode=structured.isChecked(),
        )
        try:
            m.payload([])
            if m.key:
                m.check()
            if (
                m.config() != w.model.config()
                or m.endpoint != w.model.endpoint
                or m.name != w.model.name
            ):
                w.invalidate()
            if m.key:
                (w.store.root / "model.json").write_text(
                    json.dumps(dict(endpoint=m.endpoint, name=m.name, **m.config())), encoding="utf8"
                )
            w.model = m
            w.mode.setText("模型 · " + m.name if m.key else "请配置模型")
            d.accept()
        except Exception as exc:
            note.setText(str(exc))

    f.addRow(button("保存设置", save, "go"))
    d.exec()
