"""用累计净需求的历史最大值独立复核无积压库存。无需联网。"""

import hashlib
import json

import numpy as np

from aceagent.store import ROOT


def check(folder):
    state = json.loads((folder / "record.json").read_bytes())
    assert state["study"] == "exploration" and state["model_kind"] == "inventory"
    assert state["plan"]["metric"] == "shortage"
    assert state["calls"] == len(state["requests"]) == 3
    assert all(r["thinking"] == "high" for r in state["requests"])
    first, second = state["reviews"]
    assert second["previous_assessment"] == first["assessment"]
    assert second["prior_expected"] == first["expected"]
    assert first["batch"] == state["batches"][1]
    assert second["verification"]["met"]
    demand = np.array(state["plan"]["spec"]["demand"])
    rows = {r["id"]: r for r in second["verification"]["rows"]}
    assert len(rows) == len(state["observations"]) == 5
    forecasts = dict(zip(first["batch"]["points"], first["batch"]["predictions"], strict=True))
    assert len(forecasts) == 2
    for obs in state["observations"]:
        t = obs["trial"]
        k, ident = t["point"]["k"], t["id"]
        row = rows[ident]
        path = folder / (ident + ".npz")
        assert hashlib.sha256(path.read_bytes()).hexdigest() == state["artifacts"][ident]
        days = np.arange(1, len(demand) + 1)
        net = demand.cumsum() - k * days
        lost = np.maximum.accumulate(np.r_[0, net])
        with np.load(path, allow_pickle=False) as data:
            np.testing.assert_array_equal(data["t"], days)
            np.testing.assert_allclose(data["y"], np.vstack([lost[1:] - net, np.diff(lost)]))
        assert row["parameter"] == k and row["value"] == obs["metrics"]["response"] == lost[-1]
        assert t["prediction"] == row["prediction"] == forecasts.get(k)
        assert row["delta"] == (lost[-1] - forecasts[k] if k in forecasts else None)
    return [rows[key]["delta"] for key in rows if rows[key]["prediction"] is not None]


if __name__ == "__main__":
    print("5 samples verified. Observed minus predicted", check(ROOT / "examples" / "explore04"))
