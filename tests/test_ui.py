from aceagent.llm import Model
from aceagent.store import Store
from aceagent.ui.app import Window, prepare_display
from tests.test_tools import plan


def test_interface(qapp, qtbot, tmp_path, monkeypatch):
    prepare_display(qapp)
    w = Window(Store(tmp_path))
    qtbot.addWidget(w)
    w.show()
    assert not hasattr(w, "kind") and not hasattr(w, "study")
    assert "等待输入" in w.detected.text()
    w.analyze.click()
    assert "配置" in w.notice.text()
    w.model = Model("https://example.invalid", "example", "test-only")
    def ask(_self, prompt, _ctx):
        if "识别用户的科研计算任务" in prompt:
            return dict(status="supported", model_kind="ivp", study="comparison", confidence=1)
        return plan().model_dump(exclude={"rhs"})

    monkeypatch.setattr(Model, "ask", ask)
    w.eq.setPlainText("du/dt=v; v'=-k*u")
    w.cond.setPlainText("u(0)=1,v(0)=0,k=[1,4]")
    w.goal.setPlainText("试验")
    assert "等待模型识别" in w.detected.text()
    w.analyze.click()
    qtbot.waitUntil(lambda: w.job is None, timeout=5000)
    assert "已识别" in w.detected.text()
    assert w.approve.isEnabled() and w.pages.currentIndex() == 1
    w.fields["target"].setText("0")
    w.validate()
    assert not w.approve.isEnabled()
    w.fields["target"].setText("0.0001")
    w.validate()
    assert w.approve.isEnabled()
    w.eq.setPlainText("dy/dt=1")
    assert not w.approve.isEnabled()
    w.replay()
    assert w.pages.currentIndex() == 2 and w.table.rowCount() == 12 and not w.resume_button.isEnabled()
    assert w.trace.count() == 12 and "T012" in w.report.toPlainText()
    assert w.store.history() == []
