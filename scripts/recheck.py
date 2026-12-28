"""复跑真实模型决定的批次，只做数值复核，不发起新的模型请求。"""

import json

from aceagent.contracts import Batch, ExperimentPlan, Trial
from aceagent.runtime.policy import compile_batch
from aceagent.store import ROOT
from tools.solvers.ode import solve
from tools.verification.trajectory import assess


def replay():
    sample = ROOT / "examples/real"
    record = json.loads((sample / "record.json").read_text(encoding="utf8"))
    plan = ExperimentPlan.model_validate(record["plan"])
    result = []
    past = []
    files = {}
    for n, raw in enumerate(record["batches"], 1):
        batch = Batch.model_validate(raw)
        qs = compile_batch(plan, batch, past, n, record["budget"]["trials"] - len(past))
        for t in qs:
            saved = record["observations"][len(past)]
            assert t == Trial.model_validate(saved["trial"])
            obs, z = solve(plan, t, record["budget"]["rhs"], lambda: None)
            assert obs.status == "complete" and obs.elapsed > 0
            files[t.id] = z
            assess(plan, obs, z, [files[k] for k in t.refs])
            assert obs.verdict == saved["verdict"]
            result.append(
                {
                    "id": t.id,
                    "batch": n,
                    "method": t.method,
                    "rtol": t.rtol,
                    "verdict": obs.verdict,
                    "max_error": obs.metrics.get("error"),
                    "rhs": obs.calls,
                    "ms": round(obs.elapsed * 1000, 4),
                }
            )
            past.append(obs)
    assert len(past) == len(record["observations"]) == 12
    return result


if __name__ == "__main__":
    data = replay()
    print(json.dumps(data, indent=2))
    print("Compared 12 verdicts", min(x["ms"] for x in data), max(x["ms"] for x in data))
