"""0.2 的结构化验收、运行中监督、依赖隔离、恢复和计量。"""

import csv
import json
from copy import deepcopy

import pytest

from aceagent.agent.memory import brief
from aceagent.contracts import Budget, Coverage, Decision, ExperimentPlan, Observation, ResearchTask
from aceagent.runtime.acceptance import coverage
from aceagent.runtime.policy import validate_decision
from aceagent.service import create, run
from aceagent.store import ROOT, Store
from tests.test_cycle import Mock, init
from tests.test_tools import plan

STUDY_RECORD = ROOT / "tests" / "fixtures" / "study-0.1.1" / "record.json"


def load_history():
    data = json.loads(STUDY_RECORD.read_text(encoding="utf8"))
    return ExperimentPlan.model_validate(data["plan"]), [
        Observation.model_validate(x) for x in data["observations"]
    ]


def test_coverage():
    p, h = load_history()
    p.coverage = Coverage(
        min_methods=2, min_passing=2, required_methods=["BDF", "LSODA"], baseline="RK45"
    )
    assert coverage(p, h)["met"]
    assert not coverage(p, h[:4])["met"]
    assert not coverage(p, h[:4] + [h[5]])["met"]
    p.coverage = Coverage(min_methods=2)
    assert coverage(p, h[:4])["met"]  # 比较包括有效的超标基线
    assert not coverage(p, h[:2] + [h[3], h[5]])["met"]
    h[3].trial.point = {"k": 2}
    assert not coverage(p, h[:4])["met"]
    p.coverage = Coverage(required_points=[{"k": 2}, {"k": 161}])
    assert not coverage(p, h[:4])["met"]
    assert coverage(p, h)["met"]


def test_v011_single_method_cannot_finish():
    p, h = load_history()
    p.coverage = Coverage(min_methods=2)
    d = Decision(
        action="finish", assessment=dict(summary="完成", gaps="", evidence=["T004"]), reason="完成"
    )
    with pytest.raises(ValueError, match="验收缺口"):
        validate_decision(d, h[:2] + [h[3]], p)
    assert brief(h[5])["rhs_calls"] == 517 and "nfev" not in brief(h[5])["metrics"]


def test_report_counters(tmp_path):
    from aceagent.report import export

    state = json.loads(STUDY_RECORD.read_text(encoding="utf8"))
    export(tmp_path, state)
    with (tmp_path / "trials.csv").open(encoding="utf-8-sig") as f:
        row = list(csv.DictReader(f))[5]
    assert row["rhs_calls"] == "517" and float(row["scipy_nfev"]) == 498
    assert "实际调用 517 · nfev 498" in (tmp_path / "report.md").read_text(encoding="utf8")


def test_coverage_conflict():
    p = plan()
    for rule in [
        dict(min_methods=3),
        dict(baseline="BDF"),
        dict(required_methods=["ABC"]),
        dict(required_points=[{"k": 10}]),
    ]:
        with pytest.raises(ValueError):
            ExperimentPlan.model_validate({**p.model_dump(), "coverage": rule})


def grouped(tmp_path):
    st = Store(tmp_path)
    model = Mock()
    p = plan()
    p.first.points = [{"k": 1}, {"k": 2}]
    task = ResearchTask(
        model_kind="ivp", study="comparison", equations="du/dt=v; v'=-k*u", conditions="", objective="比较"
    )
    return st, create(st, model, task, p, Budget()), model


def test_hold_group(tmp_path):
    st, key, m = grouped(tmp_path)
    (st.folder(key) / "hold-T001").touch()
    s = run(st, key, m)
    assert s["status"] == "分组已暂停" and len(s["observations"]) == 3
    assert s["observations"][0]["trial"]["point"] == {"k": 2}
    assert not m.ctx
    s = run(st, key, m)
    assert s["status"] == "模型评估完成"
    assert len({o["trial"]["id"] for o in s["observations"]}) == 7


def test_failed_reference_isolation(tmp_path, monkeypatch):
    from aceagent.runtime import scheduler

    st, key, m = grouped(tmp_path)
    original = scheduler.solve

    def solve(p, t, *args):
        if t.id == "T001":
            return Observation(
                trial=t, status="failed", calls=11, elapsed=0.03, message="模拟参考失败"
            ), None
        return original(p, t, *args)

    monkeypatch.setattr(scheduler, "solve", solve)
    s = run(st, key, m)
    assert [r["trial"]["id"] for r in s["skipped"]] == ["T002", "T003"]
    assert s["observations"][3]["trial"]["id"] == "T006"
    assert s["observations"][3]["verdict"] == "pass"
    assert len(m.ctx[0]["skipped"]) == 2 and m.ctx[0]["alerts"][0]["level"] == "异常"


def test_inside_solver_pause(tmp_path):
    st, key, m = init(tmp_path)
    flag = st.folder(key) / "pause"
    paused = []

    def callback(s):
        if s["status"] == "积分暂停":
            paused.append(deepcopy(s["progress"]))
            flag.unlink()
        elif s["pending"] and s["pending"]["id"] == "T001" and not paused:
            flag.touch()

    s = run(st, key, m, callback=callback)
    assert paused[0]["id"] == "T001"
    assert s["status"] == "模型评估完成" and len(s["observations"]) == 4


def test_cap_alert(tmp_path):
    st, key, m = init(tmp_path, rhs=500)
    s = run(st, key, m)
    assert s["alerts"][0]["level"] == "预警"
    assert s["alerts"][1]["level"] == "异常" and s["observations"][0]["calls"] == 500


def test_recovery_no_budget(tmp_path):
    st, key, m = init(tmp_path, trials=3)
    s = st.read(key)
    s["pending"] = s["queue"][0]
    st.save(s)
    with pytest.raises(ValueError, match="额度"):
        run(st, key, m, recovery="retry:T001")
    assert st.read(key) == s


def test_recovery_references(tmp_path):
    st, key, m = init(tmp_path)
    s = st.read(key)
    s["pending"] = s["queue"][0]
    st.save(s)
    out = run(st, key, m, recovery="retry:T001")
    assert out["status"] == "模型评估完成"
    trials = [o["trial"] for o in out["observations"]]
    assert len({t["id"] for t in trials}) == len(trials) == 5
    assert trials[1]["parent"] == "T001"
    assert trials[3]["refs"] == ["T004", "T002"]


def test_missing_coverage_limited(tmp_path):
    st, key, m = init(tmp_path, calls=3)
    s = st.read(key)
    s["plan"]["coverage"]["required_points"] = [{"k": 2}]
    st.save(s)
    out = run(st, key, m)
    assert out["status"] == "有限结论" and "验收缺口" in out["note"]
    assert not m.ctx[-1]["verification"]["met"]


def test_archive_v02():
    from scripts.study_check import verify

    folder = ROOT / "examples/study02"
    rows = verify(folder)
    assert rows["T003"]["verdict"] == "miss" and rows["T005"]["rhs"] == 2356
    assert rows["T005"]["nfev"] == 2351
    s = json.loads((folder / "record.json").read_text(encoding="utf8"))
    p = ExperimentPlan.model_validate(s["plan"])
    h = [Observation.model_validate(o) for o in s["observations"]]
    assert not coverage(p, h[:3])["met"] and coverage(p, h)["met"]


def test_impossible_coverage_budget(tmp_path):
    p = plan()
    p.coverage = Coverage(required_points=[{"k": 1}, {"k": 2}], min_methods=2)
    task = ResearchTask(
        model_kind="ivp", study="comparison", equations="du/dt=v; v'=-k*u", conditions="", objective="比较"
    )
    with pytest.raises(ValueError, match="至少需要 8"):
        create(Store(tmp_path), Mock(), task, p, Budget(trials=7))


def test_legacy_read_and_resume(tmp_path):
    st, key, m = init(tmp_path)
    s = st.read(key)
    s["format"] = 1
    s["plan"].pop("coverage")
    for k in ("held", "alerts", "phase", "progress", "approval_changes"):
        s.pop(k)
    st.save(s)
    result = run(st, key, m)
    assert result["status"] == "模型评估完成" and "coverage" not in result["plan"]


def test_approval_changes_and_replay(tmp_path, qtbot, monkeypatch):
    from types import SimpleNamespace

    from aceagent.llm import Model
    from aceagent.ui.app import Window
    from aceagent.ui.plan import show_plan

    st = Store(tmp_path)
    w = Window(st)
    qtbot.addWidget(w)
    w.show()
    w.replay("study02")
    assert "已满足" in w.alert_view.toPlainText() and "982" in w.alert_view.toPlainText()
    assert w.trace.count() == 5 and not w.resume_button.isEnabled()
    w.eq.setPlainText("du/dt=v; v'=-k*u")
    w.cond.setPlainText("u(0)=1,v(0)=0,k=[1,4]")
    w.goal.setPlainText("比较算法")
    w.model = Model(key="dummy")
    w.recognized_axes = ("ivp", "comparison")
    show_plan(w, plan())
    w.checks["min_methods"].setValue(3)
    w.validate()
    assert not w.approve.isEnabled()
    w.checks["min_methods"].setValue(2)
    w.validate()
    assert w.approve.isEnabled()
    monkeypatch.setattr("aceagent.ui.app.start", lambda *args: SimpleNamespace(poll=lambda: None))
    w.approve.click()
    assert st.read(w.key)["approval_changes"]["coverage"]["approved"]["min_methods"] == 2


def test_recovery_dialog(tmp_path, qtbot, monkeypatch):
    from types import SimpleNamespace

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox

    from aceagent.llm import Model
    from aceagent.ui.app import Window

    st, key, m = init(tmp_path)
    s = st.read(key)
    s["pending"] = s["queue"][0]
    s["status"] = "运行中"
    st.save(s)
    w = Window(st)
    w.model = Model(m.endpoint, m.name, "test")
    qtbot.addWidget(w)
    w.show()
    w.open_history(w.archive.item(0))
    starts = []

    def launch(*args, **kw):
        starts.append(kw["recovery"])
        return SimpleNamespace(poll=lambda: None)

    monkeypatch.setattr("aceagent.ui.app.start", launch)

    def click(text):
        d = QApplication.activeModalWidget()
        assert isinstance(d, QMessageBox)
        next(b for b in d.buttons() if b.text() == text).click()

    QTimer.singleShot(20, lambda: click("暂不恢复"))
    w.resume_button.click()
    assert not starts and st.read(key) == s
    QTimer.singleShot(20, lambda: click("从初值重算"))
    w.resume_button.click()
    assert starts == ["retry:T001"]
