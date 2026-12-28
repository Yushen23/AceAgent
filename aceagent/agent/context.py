from aceagent.agent.memory import recall
from aceagent.catalog import CATALOG
from aceagent.contracts import ExperimentPlan
from aceagent.runtime.acceptance import coverage


def review_context(state, history):
    return dict(
        task=state["task"],
        approved=state["plan"],
        budget=state["budget"],
        batch=state["batches"][-1],
        catalog=CATALOG,
        memory=recall(state, history),
        verification=coverage(ExperimentPlan.model_validate(state["plan"]), history),
        remaining_seconds=max(0, state["budget"]["seconds"] - state["elapsed"]),
        alerts=state.get("alerts", [])[-8:],
        skipped=[
            {"id": x["trial"]["id"], "point": x["trial"]["point"], "reason": x["reason"]}
            for x in state["skipped"][-8:]
        ],
        events=[e for e in state["events"] if not e.startswith("检索资料 · ")][-6:],
        corrections=state["feedback"][-3:],
        remaining_trials=state["budget"]["trials"] - len(history),
        remaining_calls=state["budget"]["calls"] - state["calls"],
        answered=state.get("answers", [])[-2:],
        previous_points_with_valid_references=[
            o.trial.point
            for o in history
            if o.trial.role == "reference" and o.trial.refs and o.verdict == "reference"
        ][-40:],
    )
