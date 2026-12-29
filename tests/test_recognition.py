import pytest

from aceagent.agent.recognition import resolve
from aceagent.contracts import ResearchTask


class Recognizer:
    supports_task_recognition = True

    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def ask(self, prompt, context):
        self.calls.append((prompt, context))
        return self.answer


def task():
    return ResearchTask(
        equations="y'=-k*y",
        conditions="y(0)=1, t=[0,1], k=[1,9]",
        objective="探索 k 对终点 y(1) 的影响",
    )


def test_supported_recognition_resolves_axes():
    model = Recognizer(
        {
            "recognition": {
                "status": "supported",
                "model_kind": "ivp",
                "study": "exploration",
                "confidence": 0.96,
            }
        }
    )
    t = task()
    assert resolve(model, t) is True
    assert (t.model_kind, t.study, t._planning_calls) == ("ivp", "exploration", 2)
    assert model.calls[0][1]["task"]["model_kind"] == "auto"


@pytest.mark.parametrize("status", ["ambiguous", "unsupported"])
def test_non_supported_recognition_stops_before_planning(status):
    model = Recognizer(
        {
            "recognition": {
                "status": status,
                "model_kind": "unknown",
                "study": "unknown",
                "confidence": 0.2,
                "missing_information": ["边界条件"],
            }
        }
    )
    with pytest.raises(ValueError, match="边界条件"):
        resolve(model, task())
    assert len(model.calls) == 1


def test_legacy_plan_response_is_rejected_for_auto_task():
    model = Recognizer({"method": "DOP853", "metric": "terminal"})
    with pytest.raises(ValueError, match="结构化任务识别"):
        resolve(model, task())


def test_planner_does_not_fallback_to_offline_task_parser():
    from aceagent.agent.planner import propose
    from aceagent.contracts import Budget

    model = Recognizer({"method": "DOP853", "metric": "terminal"})
    with pytest.raises(ValueError, match="结构化任务识别"):
        propose(model, task(), Budget())


def test_extra_model_fields_do_not_break_recognition():
    model = Recognizer(
        {
            "recognition": {
                "status": "supported",
                "model_kind": "ivp",
                "study": "exploration",
                "confidence": 0.9,
                "type": "json_object",
            }
        }
    )
    assert resolve(model, task()) is True
