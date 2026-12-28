"""真实数值计算，模型提议由固定测试夹具提供。"""

import math
import random
from types import SimpleNamespace

import numpy as np
import pytest

from aceagent.agent.planner import propose
from aceagent.contracts import Budget
from aceagent.core.capabilities import require
from aceagent.examples import EXAMPLES
from aceagent.llm import Model
from aceagent.research import exploration
from aceagent.service import create, run
from aceagent.store import ROOT, Store
from aceagent.ui.app import Window
from scripts.check_explore import check
from tools.solvers import boundary as fd

CASES = {t.model_kind: t for t in EXAMPLES.values() if t.study == "exploration"}


class Stub:
    endpoint = "https://example.invalid"
    name = "test"

    def __init__(self):
        self.contexts = []

    def check(self):
        pass

    def ask(self, instruction, ctx):
        self.contexts.append(ctx)
        if "memory" not in ctx:
            method, metric = {
                "ivp": ("DOP853", "terminal"),
                "bvp_1d": ("banded", "midpoint"),
                "inventory": ("inventory", "shortage"),
            }[ctx["spec"]["kind"]]
            return dict(
                method=method,
                metric=metric,
                minimum=5,
                first=dict(points=[1, 5, 9], purpose="基线"),
                strategy="分层",
                supervision="批末",
            )
        evidence = ctx["memory"]["current"][-1]["id"]
        met = ctx["verification"]["met"]
        return dict(
            assessment=dict(summary="复核", gaps="仅采样", evidence=[evidence]),
            reason="加密" if not met else "完成",
            action="finish" if met else "continue",
            expected="下降",
            batch=None if met else dict(points=[2, 3], predictions=[37, 31], purpose="验证"),
        )


def setup(root, task):
    model = Stub()
    store = Store(root)
    p = propose(model, task, Budget())
    return store, create(store, model, task, p, Budget()), model


@pytest.mark.parametrize("kind", CASES)
def test_explore(tmp_path, kind):
    store, key, m = setup(tmp_path, CASES[kind])
    s = run(store, key, m)
    assert s["status"] == "模型评估完成", (s["note"], s["events"][-3:])
    assert s["study"] == "exploration" and s["model_kind"] == kind
    assert len(s["observations"]) == (5 if kind == "inventory" else 15)
    assert len(s["reviews"]) == 2
    assert m.contexts[-1]["previous_expectation"] == "下降"
    samples = s["reviews"][-1]["verification"]["rows"]
    assert len(samples) == 5
    for r in samples:
        k = r["parameter"]
        if kind == "inventory":
            if k == 3:
                assert r["value"] == 29 and r["delta"] == -2
        elif kind == "ivp":
            assert r["value"] == pytest.approx(1.6 * math.exp(-k), abs=1e-7)
        else:
            assert r["value"] == pytest.approx(4 / (math.pi**2 + k), abs=1e-4)
    assert "实测" in (store.folder(key) / "report.html").read_text(encoding="utf8")
    assert "prediction" in (store.folder(key) / "trials.csv").read_text(encoding="utf-8-sig")


def test_archive():
    assert check(ROOT / "examples" / "explore04") == [-0.5, -7.0]


@pytest.mark.parametrize(
    "kind, study, gap",
    [
        ("inventory", "comparison", "轨迹"),
        ("ivp", "convergence", "网格"),
        ("bvp_1d", "comparison", "算法成本"),
        ("bvp_1d", "inversion", "损失函数"),
        ("inventory", "multiobjective", "候选排序"),
        ("external", "exploration", "可信适配器"),
    ],
)
def test_incompatible(kind, study, gap):
    with pytest.raises(ValueError, match=gap):
        require(kind, study)


@pytest.mark.parametrize(
    "objective,equations,match",
    [
        ("参数反演", "y'=-k*y", "观测数据"),
        ("多目标优化", "inventory", "可行性"),
        ("探索参数", "solver.py", "独立环境"),
    ],
)
def test_unavailable_before_request(objective, equations, match):
    model = Stub()
    task = CASES["ivp"].model_copy(
        update=dict(objective=objective, equations=equations, study="auto", model_kind="auto")
    )
    with pytest.raises(ValueError, match=match):
        propose(model, task, Budget())
    assert not model.contexts


def test_guardrails():
    m = Stub()
    task = CASES["bvp_1d"]
    with pytest.raises(ValueError, match="冲突"):
        propose(m, task.model_copy(update=dict(conditions="u(0)=0,u(1)=0,u=[1,9]")), Budget())
    with pytest.raises(ValueError, match="指标"):
        propose(m, task, Budget(), disabled=["midpoint", "peak_abs"])
    with pytest.raises(ValueError, match="至少"):
        propose(m, task, Budget(trials=8))
    assert not m.contexts
    p = propose(m, task, Budget())
    for points, predictions, available, msg in [
        ([2], [], 3, "预测"),
        ([2, 2], [0, 0], 6, "重复"),
        ([10], [1], 3, "授权"),
        ([2], [1], 2, "预算"),
    ]:
        batch = exploration.SampleBatch(points=points, predictions=predictions, purpose="test")
        with pytest.raises(ValueError, match=msg):
            exploration.compile(p, batch, [], 2, available)


def test_resume(tmp_path):
    store, key, m = setup(tmp_path, CASES["ivp"])
    marker = store.folder(key) / "pause"
    marker.touch()
    assert run(store, key, m)["status"] == "已暂停"
    marker.unlink()
    s = run(store, key, m)
    assert s["reviews"][-1]["verification"]["valid"] == 5


def test_wrong_grid_and_task(tmp_path):
    store, key, m = setup(tmp_path, CASES["bvp_1d"])
    s = store.read(key)
    s["queue"][0]["point"]["N"] = 128
    store.save(s)
    outcome = run(store, key, m)
    assert outcome["status"] == "已暂停" and not outcome["observations"]
    s["plan"]["spec"]["problem"]["left"] = 0.2
    store.save(s)
    with pytest.raises(ValueError, match="不一致"):
        run(store, key, m)


def test_premature_finish(tmp_path):
    store, key, m = setup(tmp_path, CASES["inventory"])
    ask = m.ask

    def force_finish(instruction, ctx):
        answer = ask(instruction, ctx)
        return dict(answer, action="finish", batch=None)

    m.ask = force_finish
    s = run(store, key, m)
    assert s["status"] == "待复核" and "验收缺口" in s["feedback"][-1]
    assert len(s["observations"]) == 3


@pytest.mark.parametrize("kind", CASES)
def test_desktop(tmp_path, qtbot, monkeypatch, kind):
    w = Window(Store(tmp_path))
    qtbot.addWidget(w)
    w.model = Model(key="fake")
    m = Stub()
    monkeypatch.setattr(Model, "ask", lambda self, msg, ctx: m.ask(msg, ctx))

    def launch(store, key, model, *args):
        run(store, key, model)
        return SimpleNamespace(poll=lambda: 0)

    monkeypatch.setattr("aceagent.ui.app.start", launch)
    w.show()
    task = CASES[kind]
    w.eq.setPlainText(task.equations)
    w.cond.setPlainText(task.conditions)
    w.goal.setPlainText(task.objective)
    w.analyze.click()
    qtbot.waitUntil(lambda: w.job is None, timeout=5000)
    assert w.approve.isEnabled(), w.notice.text()
    w.study_fields["bounds"].setText("1,8")
    w.validate()
    assert not w.approve.isEnabled()
    w.study_fields["points"].setText("1,4,8")
    w.validate()
    assert w.approve.isEnabled(), w.notice.text()
    w.approve.click()
    w.poll()
    assert w.state["status"] == "模型评估完成", w.notice.text()
    assert w.state["approval_changes"]["bounds"]["approved"] == [1, 8]
    assert w.trace.count() == (5 if kind == "inventory" else 15)
    assert "实测" in w.report.toPlainText()
    w.replay("explore04")
    assert w.table.item(4, 5).text() == "-7"


def test_randomized_mesh_equivalence():
    rng = random.Random(34100611)
    for _ in range(8):
        k, force = rng.uniform(0.15, 8), rng.uniform(0.1, 10)
        problem = SimpleNamespace(left=0, right=0, q=str(k), f=f"{force}*sin(pi*x)")
        matrix = fd.assemble(problem, 128)
        y = fd.banded(matrix)
        np.testing.assert_allclose(y, fd.sparse(matrix), atol=1e-10, rtol=1e-10)
        assert y[64] == pytest.approx(force / (math.pi**2 + k), abs=1e-4)
