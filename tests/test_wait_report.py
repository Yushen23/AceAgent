"""慢模型、取消、晚到结果和报告的独立回归。"""

import json
from threading import Event

import pytest

from aceagent.llm import Model
from aceagent.research_report import document, markdown
from aceagent.store import ROOT, Store
from aceagent.ui.app import Window
from scripts.random_cases import choose_seed, generate


@pytest.mark.parametrize("action", ["cancel", "timeout", "edit", "close"])
def test_slow_response(tmp_path, qtbot, monkeypatch, action):
    seed = choose_seed()
    case = next(generate(seed))
    print(seed, case.task)
    started = Event()
    release = Event()

    def ask(self, prompt, ctx):
        started.set()
        release.wait(6)
        if "识别用户的科研计算任务" in prompt:
            return dict(status="supported", model_kind="ivp", study="comparison", confidence=1)
        return case.plan.model_dump(exclude={"rhs"})

    monkeypatch.setattr(Model, "ask", ask)
    w = Window(Store(tmp_path))
    qtbot.addWidget(w)
    w.show()
    w.model = Model(key="demo")
    w.eq.setPlainText(case.task.equations)
    w.goal.setPlainText(case.task.objective)
    w.cond.setPlainText(case.task.conditions)
    w.analyze.click()
    job = w.job
    try:
        qtbot.waitUntil(started.is_set)
        assert w.pages.isEnabled() and w.wait_box.isVisible() and not w.analyze.isEnabled()
        assert "生成实验方案" in w.wait_label.text()
        if action == "cancel":
            w.cancel_button.click()
        elif action == "edit":
            w.goal.setPlainText("新研究问题")
        elif action == "close":
            w.close()
            assert not w.isVisible()
        else:
            job.started -= 120
            qtbot.waitUntil(lambda: w.job is None)
            assert "超过等待时限" in w.notice.text()
        assert job.cancel.is_set() and w.job is None and not w.wait_box.isVisible()
        assert w.analyze.isEnabled() and w.task().equations == case.task.equations
        if action == "cancel":
            result = case.plan.model_dump(exclude={"rhs"})
            result["strategy"] = "重试后新方案"
            def retry_ask(_self, prompt, _ctx):
                if "识别用户的科研计算任务" in prompt:
                    return dict(status="supported", model_kind="ivp", study="comparison", confidence=1)
                return result

            monkeypatch.setattr(Model, "ask", retry_ask)
            w.analyze.click()
            qtbot.waitUntil(lambda: w.job is None)
            assert w.draft.strategy == "重试后新方案"
    finally:
        release.set()
    qtbot.waitUntil(job.result.done)
    qtbot.wait(130)
    assert not w.store.history()
    if action == "cancel":
        assert w.draft.strategy == "重试后新方案"
    else:
        assert w.draft is None


def test_report_and_save(tmp_path, qtbot, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    w = Window(Store(tmp_path))
    qtbot.addWidget(w)
    w.show()
    w.replay("study02")
    w.nav[3].click()
    text = w.report.toPlainText()
    assert text.index("研究问题") < text.index("实测结论") < text.index("候选方法对照")
    assert w.state["task"]["objective"] in text
    assert w.state["task"]["equations"] in text
    assert "T003" in text and "主参考" in text and "不能据此证明" in text
    assert "T005" in w.evidence.toPlainText()
    target = tmp_path / "export.html"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(target), ""))
    w.save_report.click()
    assert "研究问题" in target.read_text(encoding="utf8")
    assert w.store.history() == []


def test_no_valid_candidate():
    state = json.loads((ROOT / "examples/study02/record.json").read_text(encoding="utf8"))
    state["task"]["objective"] = "<script>bad()</script>"
    state["observations"] = state["observations"][:3]
    state["reviews"] = []
    state["status"] = "已暂停"
    assert "暂无全部通过" in markdown(state)
    assert "<script>" not in document(state)
    assert "最短耗时" not in document(state)
    state["observations"] = []
    assert "尚无候选" in markdown(state)
