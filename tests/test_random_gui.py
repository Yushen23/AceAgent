"""从实际按钮触发完整流程。网络与进程由本测试替代，数值求解实际执行。"""

import os
from types import SimpleNamespace

import numpy as np
import pytest

from aceagent.llm import Model
from aceagent.service import run
from aceagent.store import Store
from aceagent.ui.app import Window, prepare_display
from scripts.random_cases import choose_seed, generate

SEED = choose_seed(os.environ.get("ACE_TEST_SEED"))
CASES = list(generate(SEED))


def test_seed():
    assert CASES == list(generate(SEED))
    assert len({c.task.equations for c in CASES}) == 4


@pytest.mark.parametrize("case", CASES, ids=lambda c: f"{c.family}-seed{SEED}")
def test_random_submit(case, qapp, qtbot, tmp_path, monkeypatch):
    prepare_display(qapp)
    print("seed", SEED, case.task)
    store = Store(tmp_path)
    w = Window(store)
    qtbot.addWidget(w)
    w.show()
    w.model = Model("https://example.invalid", "test", "dummy")
    w.eq.setPlainText(case.task.equations)
    w.cond.setPlainText(case.task.conditions)
    w.goal.setPlainText(case.task.objective)

    def ask(self, prompt, ctx):
        if "识别用户的科研计算任务" in prompt:
            return dict(status="supported", model_kind="ivp", study="comparison", confidence=1)
        if "memory" not in ctx:
            assert ctx["rhs"] == case.plan.rhs
            assert ctx["fixed_parameters"] == case.plan.first.points[0]
            proposal = case.plan.model_dump(exclude={"rhs"})
            if case.family == "logistic":
                # 模拟模型漏报固定参数，仍应按原方程及用户给定的值执行。
                proposal["bounds"] = {}
                proposal["first"]["points"] = [{}]
            return proposal
        current = ctx["memory"]["current"][-1]
        first = not ctx["memory"]["last_assessment"]
        return dict(
            action="continue" if first else "finish",
            reason="对照" if first else "完成",
            assessment=dict(summary="复核结果", evidence=[current["id"]], gaps="单点"),
            batch=dict(
                methods=case.plan.methods[1:], points=case.plan.first.points, rtol=1e-7, purpose="补测"
            )
            if first
            else None,
        )

    starts = []

    def launch(db, key, model, answer):
        starts.append(key)
        run(db, key, model, answer)
        return SimpleNamespace(poll=lambda: 0)

    monkeypatch.setattr(Model, "ask", ask)
    monkeypatch.setattr("aceagent.ui.app.start", launch)
    w.analyze.click()
    qtbot.waitUntil(lambda: w.job is None, timeout=5000)
    assert w.approve.isEnabled(), w.notice.text()
    assert w.draft.bounds == case.plan.bounds and w.draft.first.points == case.plan.first.points
    w.approve.click()
    assert starts == [w.key], w.notice.text()
    assert w.archive.count() == 1 and not w.approve.isEnabled()
    assert w.state["status"] == "模型评估完成" and w.table.rowCount() == 4
    assert w.pages.currentIndex() == 2 and w.trace.count() == 4
    assert len(w.state["reviews"]) == 2
    for o in w.state["observations"]:
        t, y = store.arrays(w.key, o["trial"]["id"])
        np.testing.assert_allclose(y, case.exact(t), atol=1e-5, rtol=1e-5)
    assert (store.folder(w.key) / "report.md").exists()
    w.nav[3].click()
    assert "T004" in w.report.toPlainText()


def test_launch_failure_then_resume(qapp, qtbot, tmp_path, monkeypatch):
    from aceagent.ui.plan import show_plan

    case = CASES[0]
    prepare_display(qapp)
    db = Store(tmp_path)
    w = Window(db)
    qtbot.addWidget(w)
    w.show()
    w.model = Model("https://example.invalid", "test", "dummy")
    w.eq.setPlainText(case.task.equations)
    w.cond.setPlainText(case.task.conditions)
    w.goal.setPlainText(case.task.objective)
    w.recognized_axes = ("ivp", "comparison")
    w.planning = 1
    show_plan(w, case.plan)
    starts = []

    def launch(store, key, model, answer):
        starts.append(key)
        if len(starts) == 1:
            raise OSError("模拟启动失败")
        return SimpleNamespace(poll=lambda: None)

    monkeypatch.setattr("aceagent.ui.app.start", launch)
    w.approve.click()
    assert "任务已保存" in w.notice.text() and w.resume_button.isEnabled()
    assert w.archive.count() == 1 and db.read(w.key)["status"] == "待执行"
    old = w.key
    w.close()
    other = Window(db)
    qtbot.addWidget(other)
    other.show()
    other.model = w.model
    assert "待执行" in other.notice.text()
    other.open_history(other.archive.item(0))
    assert "待执行" in other.live.text()
    other.resume_button.click()
    assert starts == [old, old] and len(db.history()) == 1 and not other.resume_button.isEnabled()
