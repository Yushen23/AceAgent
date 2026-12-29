import secrets
from types import SimpleNamespace

import pytest

from aceagent.agent.planner import propose
from aceagent.contracts import Budget, Decision
from aceagent.examples import EXAMPLES
from aceagent.extensions import mesh, registry
from aceagent.extensions.registry import Missing, Tool
from aceagent.llm import Model, Unavailable
from aceagent.runtime.policy import validate_decision
from aceagent.service import create, run
from aceagent.store import Store
from aceagent.ui.app import Window
from tests.test_cycle import init

TASK = EXAMPLES["边值 · 网格加密"]


class Fake:
    endpoint = "https://example.invalid"
    name = "test"
    supports_task_recognition = True

    def __init__(self):
        self.contexts = []

    def check(self):
        pass

    def ask(self, msg, ctx):
        if "识别用户的科研计算任务" in msg:
            return dict(status="supported", model_kind="bvp_1d", study="convergence", confidence=1)
        if "observations" not in ctx:
            return dict(
                methods=["banded", "sparse"],
                first=dict(method="banded", levels=[16, 32, 64], purpose="试算"),
                start=16,
                limit=1024,
                target=0.0002,
                strategy="试算",
                supervision="核对",
            )
        self.contexts.append(ctx)
        met = ctx["verification"]["met"]
        return dict(
            assessment=dict(summary="测试", gaps="", evidence=[ctx["observations"][-1]["id"]]),
            reason="测试",
            action="finish" if met else "continue",
            expected="二阶趋势",
            batch=None
            if met
            else dict(method="banded", levels=ctx["remaining_levels"]["banded"], purpose="测试"),
        )


def prepare(root, task=TASK):
    m = Fake()
    st = Store(root)
    p = propose(m, task, Budget())
    return st, create(st, m, task, p, Budget()), m


def test_mesh(tmp_path):
    st, key, m = prepare(tmp_path)
    s = run(st, key, m)
    assert s["status"] == "模型评估完成", (s["note"], s["events"][-5:])
    assert len(s["reviews"]) == 2 and s["reviews"][-1]["prior_expected"] == "二阶趋势"
    assert s["skipped"] and s["reviews"][-1]["trigger"].startswith("已达到")
    assert [o["trial"]["point"]["N"] for o in s["observations"]] == [16, 32, 64, 128, 256]
    assert s["observations"][-1]["trial"]["refs"] == ["T003", "T004"]
    assert "T005" in (st.folder(key) / "report.html").read_text(encoding="utf8")
    assert "estimate" in (st.folder(key) / "trials.csv").read_text(encoding="utf-8-sig")


def test_disabled_and_pin(tmp_path):
    st, key, m = prepare(tmp_path)
    f = tmp_path / "disabled-tools.json"
    f.write_text('["refine3"]', encoding="utf8")
    with pytest.raises(Missing):
        run(st, key, m)
    with pytest.raises(Missing):
        propose(m, TASK, Budget(), disabled=["refine3"])
    f.write_text("[]", encoding="utf8")
    s = st.read(key)
    s["tools"]["banded"]["version"] = "bad"
    st.save(s)
    with pytest.raises(ValueError, match="版本"):
        run(st, key, m)
    assert not st.read(key)["observations"]


def test_controls(tmp_path):
    with pytest.raises(ValueError):
        propose(Fake(), TASK.model_copy(update=dict(conditions="u(0)=0")), Budget())
    with pytest.raises(ValueError):
        propose(Fake(), TASK.model_copy(update=dict(equations="-u'' = __import__('abc')")), Budget())
    p = propose(Fake(), TASK, Budget())
    for batch in [
        dict(method="bad", levels=[16]),
        dict(method="sparse", levels=[32]),
        dict(method="banded", levels=[16, 32, 64, 128]),
    ]:
        with pytest.raises(ValueError):
            mesh.compile(p, mesh.Levels(**batch, purpose="test"), [], 1, 3)


def test_graph():
    reg = registry()
    with pytest.raises(ValueError):
        reg.graph(dict(x="bvp"), dict(y=("banded", dict(system="x"))))
    with pytest.raises(ValueError):
        reg.graph({}, dict(x=("banded", dict(system="y")), y=("sparse", dict(system="x"))))
    with pytest.raises(Missing):
        reg.add(reg.items["fd2"])
    with pytest.raises(Missing):
        reg.add(Tool("bad", "x", {}, "y", lambda: 1, "", api=3))


def test_random_mesh(tmp_path):
    k = secrets.choice([2, 3, 4, 5])
    task = TASK.model_copy(update=dict(equations=f"-u'' = ({k}*pi)^2*sin({k}*pi*x)"))
    st, key, m = prepare(tmp_path, task)
    s = run(st, key, m)
    assert s["status"] == "模型评估完成", s["note"]
    o = s["observations"][-1]
    assert o["metrics"]["estimate"] == pytest.approx(o["metrics"]["node_error"], rel=0.01)
    assert o["metrics"]["node_error"] <= 0.0002


def test_pause(tmp_path):
    st, key, m = prepare(tmp_path)
    flag = st.folder(key) / "pause"

    def cb(s):
        if len(s["observations"]) == 2:
            flag.touch()

    assert run(st, key, m, callback=cb)["status"] == "已暂停"
    flag.unlink()
    result = run(st, key, m)
    assert result["status"] == "模型评估完成"
    assert len(result["observations"]) == 5


def test_timeout_claim(tmp_path):
    st, key, m = init(tmp_path)
    s = run(st, key, m)
    from aceagent.contracts import ExperimentPlan, Observation

    h = [Observation.model_validate(o) for o in s["observations"]]
    d = Decision(
        assessment=dict(summary="T004 求解超时，未完成", gaps="", evidence=["T004"]),
        action="stop",
        reason="因超时停止",
    )
    with pytest.raises(ValueError, match="矛盾"):
        validate_decision(d, h, ExperimentPlan.model_validate(s["plan"]))


def test_corrupt_input(tmp_path):
    st, key, m = prepare(tmp_path)
    path = st.folder(key) / "T001.npz"

    def cb(s):
        if len(s["observations"]) == 1 and path.exists():
            path.write_bytes(b"damaged")

    s = run(st, key, m, callback=cb)
    assert s["status"] == "已暂停" and len(s["observations"]) == 1
    assert "T001" in s["note"] and not m.contexts


def test_model(monkeypatch):
    model = Model(key="dummy", thinking="low", json_mode=True)
    assert model.payload([])["reasoning_effort"] == "low"
    assert "thinking" not in Model().payload([])
    assert model.payload([])["response_format"]["type"] == "json_object"
    for reason, content, match in [("length", "{", "截断"), ("stop", " ", "空内容")]:
        response = SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: dict(choices=[dict(finish_reason=reason, message=dict(content=content))]),
        )
        monkeypatch.setattr("httpx.post", lambda *args, **kwargs: response)
        with pytest.raises(Unavailable, match=match):
            model.ask("测试", {})
        assert model.usage[-1]["tokens"] is None


def test_desktop(tmp_path, qtbot, monkeypatch):
    st = Store(tmp_path)
    w = Window(st)
    qtbot.addWidget(w)
    w.model = Model(key="fake")
    m = Fake()
    monkeypatch.setattr(Model, "ask", lambda self, msg, ctx: m.ask(msg, ctx))

    def launch(store, key, model, *args):
        run(store, key, model)
        return SimpleNamespace(poll=lambda: 0)

    monkeypatch.setattr("aceagent.ui.app.start", launch)
    w.show()
    w.eq.setPlainText(TASK.equations)
    w.cond.setPlainText(TASK.conditions)
    w.goal.setPlainText(TASK.objective)
    w.analyze.click()
    qtbot.waitUntil(lambda: w.job is None, timeout=5000)
    assert w.approve.isEnabled(), w.notice.text()
    w.mesh_fields["target"].setText("0.0005")
    w.validate()
    w.approve.click()
    w.poll()
    assert w.state["status"] == "模型评估完成", w.notice.text()
    assert w.table.rowCount() == 4
    assert "研究问题" in w.report.toPlainText()
    assert "N = 128" in w.report.toPlainText()
    assert w.state["approval_changes"]["target"]["approved"] == 0.0005
    w.replay()
    assert w.trace.count() == 12


def test_extra_tool(tmp_path, monkeypatch):
    from examples.positive_banded import register

    original = mesh.register

    def extended(r):
        original(r)
        register(r)

    monkeypatch.setattr(mesh, "register", extended)
    r = registry()
    p = propose(Fake(), TASK, Budget())
    p.methods = ["positive_banded"]
    p.first.method = p.methods[0]
    p.target = 0.005
    mesh.selfcheck(r, p)
    st = Store(tmp_path)
    model = Fake()
    s = run(st, create(st, model, TASK, p, Budget()), model)
    assert s["status"] == "模型评估完成"
    assert all(o["trial"]["method"] == "positive_banded" for o in s["observations"])


def test_retrieval_and_alias():
    from aceagent.extensions.ivp import catalog
    from tools.solvers.boundary import resolved

    r = registry()
    assert list(catalog(r, "非刚性")["solvers"])[:2] == ["RK45", "DOP853"]
    assert list(catalog(r, "刚性")["solvers"])[:2] == ["Radau", "BDF"]
    assert not resolved(mesh.Problem(q="0", f="sin(256*pi*x)", left=0, right=0), 256)
    with pytest.raises(ValueError, match="括号"):
        propose(Fake(), TASK.model_copy(update={"equations": "-u'' + 1+x*u = x"}), Budget())


def test_interrupted_mesh(tmp_path):
    st, key, m = prepare(tmp_path)
    s = st.read(key)
    s["pending"] = s["queue"][0]
    st.save(s)
    out = run(st, key, m, recovery="retry:T001")
    assert out["status"] == "模型评估完成"
    assert out["observations"][3]["trial"]["refs"] == ["T004", "T002"]
    assert len(set(o["trial"]["id"] for o in out["observations"])) == 6


def test_live_mesh_archive():
    from scripts.check_mesh import verify

    assert len(verify()) == 5


def test_disabling_during_run(tmp_path):
    st, key, m = prepare(tmp_path)
    flag = tmp_path / "disabled-tools.json"

    def callback(s):
        if len(s["observations"]) == 1:
            flag.write_text('["refine3"]', encoding="utf8")

    s = run(st, key, m, callback=callback)
    assert s["status"] == "已暂停" and len(s["observations"]) == 1
    assert "refine3" in s["note"]
    flag.write_text("[]", encoding="utf8")
    assert run(st, key, m)["status"] == "模型评估完成"
