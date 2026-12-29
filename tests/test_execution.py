import pytest

from aceagent.contracts import Budget, ResearchTask
from aceagent.service import create, run
from aceagent.store import Store
from tests.test_cycle import Mock, init
from tests.test_tools import plan


def test_failure_prevents_comparison(tmp_path):
    st = Store(tmp_path)
    m = Mock()
    task = ResearchTask(
        model_kind="ivp", study="comparison", equations="du/dt=v; v'=-k*u", conditions="test", objective="比较"
    )
    key = create(st, m, task, plan(), Budget(rhs=500, calls=3))
    out = run(st, key, m)
    assert out["observations"][0]["status"] == "cap"
    assert all(o["trial"]["role"] == "reference" for o in out["observations"])
    assert out["skipped"] and out["status"] != "模型评估完成"
    ids = [x["trial"]["id"] for x in out["observations"] + out["skipped"]]
    assert len(ids) == len(set(ids))


def test_pending_lost(tmp_path):
    st, key, m = init(tmp_path)
    s = st.read(key)
    s["pending"] = s["queue"][0]
    s["status"] = "运行中"
    st.save(s)
    with pytest.raises(ValueError, match="确认"):
        run(st, key, m)
    assert st.read(key) == s
    state = run(st, key, m, recovery="skip:T001")
    assert state["observations"][0]["status"] == "interrupted"
    ids = [o["trial"]["id"] for o in state["observations"]]
    assert len(ids) == len(set(ids))
    assert ids.count("T001") == 1
    assert state["status"] == "待复核"
    assert "跳过" in state["feedback"][-1]
    assert len(ids) == 1


def test_repeated_cost(tmp_path):
    st, k, m = init(tmp_path)
    s = run(st, k, m)
    assert all(o["elapsed"] > 0 for o in s["observations"])
    assert s["observations"][3]["trial"]["refs"] == ["T001", "T002"]
