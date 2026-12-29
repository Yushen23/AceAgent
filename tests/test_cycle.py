import json

import pytest

from aceagent.agent.retrieval import References
from aceagent.contracts import Budget, Decision, ResearchTask
from aceagent.llm import Unavailable
from aceagent.service import create, run
from aceagent.store import Store
from tests.test_tools import plan


class Mock:
    endpoint = "https://example.invalid"
    name = "scripted"

    def __init__(self):
        self.ctx = []
        self.fail = False
        self.bad = False

    def check(self):
        pass

    def ask(self, prompt, ctx):
        self.ctx.append(ctx)
        if self.fail:
            raise Unavailable("断连")
        obs = ctx["memory"]["current"]
        evidence = obs[-1]["id"]
        first = ctx["memory"]["last_assessment"] is None
        answer = dict(
            assessment=dict(summary="基线" if first else "复核", gaps="仅局部", evidence=[evidence]),
            action="finish",
            reason="完成",
        )
        if first:
            answer.update(
                action="continue",
                reason="追加",
                batch=dict(methods=["BDF"], rtol=1e-7, points=[{"k": 1}], purpose="对照"),
            )
        if self.bad:
            if self.bad == "future":
                answer["assessment"]["evidence"] = ["T999"]
            elif self.bad == "method":
                answer["batch"]["methods"] = ["Radau"]
            else:
                answer["batch"]["points"] = [{"k": 9}]
        return answer


def init(tmp_path, **budget):
    store = Store(tmp_path)
    m = Mock()
    task = ResearchTask(
        model_kind="ivp", study="comparison", equations="du/dt=v; v'=-k*u", conditions="", objective="比较"
    )
    k = create(store, m, task, plan(), Budget(**budget))
    return store, k, m


def test_memory(tmp_path):
    st, k, m = init(tmp_path)
    s = run(st, k, m)
    assert s["status"] == "模型评估完成" and s["batch"] == 2
    assert len(s["observations"]) == 4
    assert m.ctx[-1]["memory"]["last_assessment"]["summary"] == "基线"
    assert s["calls"] == 3 and s["reviews"][-1]["assessment"]["evidence"] == ["T004"]
    assert (st.folder(k) / "report.md").exists()
    profile = json.loads((st.folder(k) / "context-profile.json").read_text(encoding="utf8"))
    assert len(profile) == 2 and profile[-1]["saved_bytes"] > 0
    assert "observations" not in profile[-1]
    assert len(json.loads((st.folder(k) / "record.json").read_text(encoding="utf8"))["reviews"]) == 2
    with pytest.raises(ValueError):
        run(st, k, m)


@pytest.mark.parametrize("violation", ["future", "method", "params"])
def test_reject(tmp_path, violation):
    st, k, m = init(tmp_path)
    m.bad = violation
    s = run(st, k, m)
    assert s["status"] == "待复核" and len(s["observations"]) == 3 and s["feedback"]


def test_resume(tmp_path):
    st, k, m = init(tmp_path)

    def pause(s):
        if len(s["observations"]) == 1:
            (st.folder(k) / "pause").touch()

    assert run(st, k, m, callback=pause)["status"] == "已暂停"
    (st.folder(k) / "pause").unlink()
    m.fail = True
    assert run(st, k, m)["status"] == "等待模型"
    m.fail = False
    s = run(st, k, m)
    assert len(s["observations"]) == 4 and s["calls"] == 4


def test_no_model_fallback(tmp_path):
    st, k, m = init(tmp_path, calls=2)
    s = run(st, k, m)
    assert s["status"] == "模型额度耗尽" and len(s["observations"]) == 3


def test_over_budget(tmp_path):
    st, k, m = init(tmp_path, trials=3)
    s = run(st, k, m)
    assert s["status"] == "待复核" and all("剩余" in x for x in s["feedback"])


def test_optional_review_text_accepts_null():
    decision = Decision.model_validate(
        {
            "assessment": {"summary": "复核", "gaps": "", "evidence": ["T001"]},
            "action": "finish",
            "reason": "完成",
            "hypothesis": None,
            "expected": None,
        }
    )
    assert decision.hypothesis == decision.expected == ""


def test_reference_ids_persist_for_resume(tmp_path):
    store = Store(tmp_path)
    model = Mock()
    task = ResearchTask(
        model_kind="ivp", study="comparison", equations="du/dt=v; v'=-k*u", conditions="", objective="比较"
    )
    refs = References(store, ("20250101-000000-aaaaaa",))
    key = create(store, model, task, plan(), Budget(), references=refs)
    assert store.read(key)["reference_ids"] == ["20250101-000000-aaaaaa"]
