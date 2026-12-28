"""随机快慢时间尺度算例。--live 使用真实模型，--verify 只从归档复核。"""

import argparse
import csv
import json
import os
import random
from getpass import getpass
from pathlib import Path

import numpy as np

from aceagent.contracts import ResearchTask
from aceagent.llm import Model
from aceagent.store import ROOT, Store
from scripts.random_cases import choose_seed
from tools.models.ode import equations

TARGET = 1e-5


def problem(seed, spiral=False):
    rng = random.Random(seed)
    k = rng.randint(100, 350)
    end = rng.randint(5, 12)
    task = ResearchTask(
        equations="u'=-k*(u-cos(t))-sin(t)",
        conditions=f"u(0)=0, t=[0,{end}], k={k} 固定",
        objective=(
            "寻找全网格最大尺度化偏差不超过 1e-5 且右端调用较少的配置。"
            "首批候选仅做一次 RK45、rtol=1e-3 作为宽松基线。允许容差 [1e-10,1e-3]。"
            "请在方案中授权多种可选方法。收到实测数据后自行选方法、容差及补测顺序，"
            "至少补测一种不同的候选方法。以实测数据作有限比较，指出未验证范围，不宣称全局最优。"
        ),
    )
    if spiral:
        k = rng.randint(5, 32) / 100
        task.equations = "x'=-k*x-3*y\ny'=3*x-k*y"
        task.conditions = f"x(0)=1, y(0)=0, t=[0,{end}], k={k} 固定"
        task.objective += "同一参数点验收要求至少实测两种候选方法，其中至少一种达标。基线为 RK45。"
    return task, k, end


def exact(grid, k, spiral):
    if spiral:
        return np.array([np.cos(3 * grid), np.sin(3 * grid)]) * np.exp(-k * grid)
    return np.array([np.cos(grid) - np.exp(-k * grid)])


def verify(folder):
    def read(name):
        return json.loads((folder / name).read_text(encoding="utf8"))

    meta = read("seed.json")
    spiral = meta.get("spiral", False)
    task, k, end = problem(meta["seed"], spiral)
    state = read("record.json")
    assert ResearchTask.model_validate(state["task"]) == task
    plan = state["plan"]
    assert plan["rhs"] == equations(task.equations)
    assert plan["time"] == [0, end] and plan["initial"] == ({"x": 1, "y": 0} if spiral else {"u": 0})
    assert plan["bounds"] == {"k": [k, k]} and plan["target"] == TARGET
    assert state["calls"] <= state["budget"]["calls"]
    obs = state["observations"]
    assert len(obs) <= state["budget"]["trials"]
    assert (folder / "report.md").stat().st_size > 0
    with (folder / "trials.csv").open(encoding="utf-8-sig") as f:
        csv_rows = list(csv.DictReader(f))
    assert [r["id"] for r in csv_rows] == [o["trial"]["id"] for o in obs]
    rows = {}
    arrays = {}
    for o, row in zip(obs, csv_rows, strict=True):
        tr = o["trial"]
        key = tr["id"]
        assert key not in rows and key == f"T{len(rows) + 1:03d}"
        assert tr["point"] == {"k": k} and o["status"] == "complete"
        assert int(row["rhs_calls"]) == o["calls"] and row["verdict"] == o["verdict"]
        assert row["method"] == tr["method"] and float(row["rtol"]) == tr["rtol"]
        assert o["file"] == key + ".npz"
        with np.load(folder / o["file"], allow_pickle=False) as f:
            t, y = f["t"], f["y"]
        np.testing.assert_array_equal(t, np.linspace(0, end, plan["grid"]))
        assert y.shape == (len(plan["initial"]), len(t)) and np.isfinite(y).all()
        arrays[key] = y

        def gap(z):
            return float(np.max(np.abs(y - z) / (1 + np.abs(z))))

        error = gap(exact(t, k, spiral))
        if tr["role"] == "reference":
            assert o["verdict"] == "reference" and error <= TARGET / 10
            if tr["refs"]:
                assert gap(arrays[tr["refs"][0]]) <= TARGET / 10
        else:
            a, b = tr["refs"]
            assert a != b and all(rows[x]["verdict"] == "reference" for x in (a, b))
            assert rows[a]["method"] != rows[b]["method"]
            np.testing.assert_allclose(gap(arrays[a]), o["metrics"]["error"], rtol=1e-10, atol=1e-14)
            assert float(row["max_error"]) == o["metrics"]["error"]
            assert o["verdict"] in {"pass", "miss"}
            assert (error <= TARGET) == (o["verdict"] == "pass")
        rows[key] = dict(
            batch=tr["batch"],
            method=tr["method"],
            rtol=tr["rtol"],
            rhs=o["calls"],
            nfev=int(o["metrics"]["nfev"]),
            verdict=o["verdict"],
            exact_error=error,
        )
    previous = None
    for i, review in enumerate(state["reviews"], 1):
        assert review["after_batch"] == i and review["previous_assessment"] == previous
        previous = review["assessment"]
        cited = [rows[x]["batch"] for x in previous["evidence"]]
        assert max(cited) == i
    assert len(state["reviews"]) == state["batch"] >= 2
    assert state["status"] in {"模型评估完成", "有限结论"}
    candidates = [r for r in rows.values() if r["verdict"] != "reference"]
    assert len({r["method"] for r in candidates}) >= 2
    return rows


def probe(folder, rows):
    """在归档之外独立求解同一合成问题，禁止把下列补测计为模型决策。"""
    from scipy.integrate import solve_ivp

    meta = json.loads((folder / "seed.json").read_text(encoding="utf8"))
    spiral = meta.get("spiral", False)
    _, k, end = problem(meta["seed"], spiral)
    grid = np.linspace(0, end, 10001)
    expected = exact(grid, k, spiral)
    cases = {i: (r["method"], r["rtol"]) for i, r in rows.items() if r["verdict"] != "reference"}
    cases.update({"extra-LSODA": ("LSODA", 1e-6), "extra-DOP853": ("DOP853", 1e-6)})
    out = {}
    for label, (method, tol) in cases.items():
        calls = 0

        def rhs(t, y):
            nonlocal calls
            calls += 1
            if spiral:
                return [-k * y[0] - 3 * y[1], 3 * y[0] - k * y[1]]
            return -k * (y - np.cos(t)) - np.sin(t)

        sol = solve_ivp(
            rhs,
            (0, end),
            [1.0, 0.0] if spiral else [0.0],
            method=method,
            rtol=tol,
            atol=tol * 1e-3,
            t_eval=grid,
        )
        assert sol.success and sol.y.shape == expected.shape
        deviation = (np.abs(sol.y - expected) / (1 + np.abs(expected))).max(axis=0)
        out[label] = dict(
            method=method,
            rtol=tol,
            grid=len(grid),
            rhs=calls,
            nfev=sol.nfev,
            exact_error=float(deviation.max()),
            outside=int((deviation > TARGET).sum()),
        )
    return out


def live(seed):
    from aceagent.ui.app import QApplication, Window, prepare_display
    from scripts.live import wait

    task, k, end = problem(seed, True)
    print(seed, task, flush=True)
    model = Model(key=getpass("API key (hidden): ").strip())
    app = QApplication.instance() or QApplication([])
    prepare_display(app)
    store = Store(ROOT / "workspace" / "validation" / str(seed))
    w = Window(store)
    w.model = model
    w.show()
    w.eq.setPlainText(task.equations)
    w.cond.setPlainText(task.conditions)
    w.goal.setPlainText(task.objective)
    w.limits["calls"].setValue(4)
    w.limits["trials"].setValue(10)
    w.analyze.click()
    wait(app, lambda: w.job is None, 115)
    assert w.approve.isEnabled(), w.notice.text()
    p = w.draft
    assert p.coverage.min_methods >= 2 and p.coverage.baseline == "RK45", p.coverage
    assert p.initial == {"x": 1, "y": 0} and p.time == (0, end) and p.bounds == {"k": (k, k)}
    assert p.target == TARGET and p.first.methods == ["RK45"] and p.first.rtol == 1e-3
    assert p.first.repeats == 1 and len(p.methods) > 1
    w.approve.click()
    assert w.key and w.key in w.processes, w.notice.text()
    folder = store.folder(w.key)
    print(folder, flush=True)
    (folder / "seed.json").write_text(json.dumps({"seed": seed, "spiral": True}), encoding="utf8")
    wait(app, lambda: not w.busy(w.key), 390)
    w.poll()
    s = store.read(w.key)
    print(s["status"], s["batch"], s["calls"], s["note"], flush=True)
    assert w.table.rowCount() == len(s["observations"])
    w.nav[3].click()
    assert w.trace.count() == len(s["observations"]) and "T003" in w.report.toPlainText()
    for index in (1, 2, 0):
        w.result_tabs.setCurrentIndex(index)
        app.processEvents()
    w.close()
    history = Window(store)
    history.show()
    history.open_history(history.archive.item(0))
    assert history.key == w.key and history.trace.count() == len(s["observations"])
    history.close()
    rows = verify(folder)
    print(json.dumps(rows, indent=2))
    (folder / "audit.json").write_text(json.dumps(rows, indent=2), encoding="utf8")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("复核依赖断言，请使用不带 -O 的 Python。")
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true", help="联网，最多四次模型请求")
    mode.add_argument("--verify", type=Path, help="仅本地复核指定归档")
    mode.add_argument("--probe", type=Path, help="另做加密网格复算和两个对照，输出 JSON")
    args = parser.parse_args()
    if args.live:
        live(choose_seed(os.environ.get("ACE_TEST_SEED")))
    else:
        folder = args.verify or args.probe
        rows = verify(folder)
        print(json.dumps(probe(folder, rows) if args.probe else rows, indent=2))
