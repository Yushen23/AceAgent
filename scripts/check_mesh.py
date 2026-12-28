"""独立复算 0.3 的合成实测样例，无网络、无用户任务。"""

import json

import numpy as np
from scipy.integrate import solve_bvp

from aceagent.store import ROOT


def verify():
    folder = ROOT / "examples" / "mesh03"
    state = json.loads((folder / "record.json").read_text(encoding="utf8"))
    assert state["plan"]["problem"] == dict(
        q="(5+2*x)", f="(3*pi)^2*sin(3*pi*x)+x*(1-x)", left=0.0, right=0.0
    )

    def eq(x, y):
        return np.array(
            [y[1], (5 + 2 * x) * y[0] - (3 * np.pi) ** 2 * np.sin(3 * np.pi * x) - x * (1 - x)]
        )

    def bc(a, b):
        return [a[0], b[0]]

    initial = np.linspace(0, 1, 51)
    references = [
        solve_bvp(eq, bc, initial, np.zeros((2, len(initial))), tol=tol, max_nodes=40000)
        for tol in (1e-6, 1e-8)
    ]
    assert all(ref.success for ref in references)
    comparisons = []
    grids = []
    for o in state["observations"]:
        t = o["trial"]
        with np.load(folder / o["file"], allow_pickle=False) as data:
            x, u = data["t"], data["y"][0]
        assert len(x) == t["point"]["N"] + 1
        a, b = [ref.sol(x)[0] for ref in references]
        gap = float(np.max(np.abs(a - b)))
        difference = float(np.max(np.abs(u - b)))
        assert gap < 1e-7
        if len(grids) > 1:
            estimate = float(np.max(np.abs(u[::2] - grids[-1])) / 3)
            assert np.isclose(estimate, o["metrics"]["estimate"], atol=1e-13, rtol=1e-10)
            assert (difference <= state["plan"]["target"]) == (o["verdict"] == "pass")
        grids.append(u)
        comparisons.append(dict(trial=t["id"], N=len(x) - 1, vs_collocation=difference, ref_gap=gap))
    assert state["reviews"][1]["previous_assessment"] == state["reviews"][0]["assessment"]
    assert state["reviews"][0]["batch"]["levels"] == [128, 256]
    assert state["reviews"][-1]["verification"]["first_N"] == 256
    return comparisons


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))
