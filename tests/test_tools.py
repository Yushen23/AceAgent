import pytest

from aceagent.contracts import ExperimentPlan, Trial
from tools.models.ode import equations, system
from tools.sampling.points import sample
from tools.solvers.ode import solve
from tools.verification.trajectory import assess


def plan():
    return ExperimentPlan(
        rhs=equations("du/dt=v; v'=-k*u"),
        initial={"u": 1, "v": 0},
        bounds={"k": [1, 4]},
        time=[0, 5],
        methods=["RK45", "BDF"],
        strategy="比较",
        supervision="复审",
        acceptance="误差",
        first=dict(methods=["RK45"], rtol=1e-5, points=[{"k": 1}], purpose="探索"),
    )


@pytest.mark.parametrize("name", ["RK45", "LSODA", "BDF", "Radau", "DOP853"])
def test_solve(name):
    p = plan()
    t = Trial(id="A", batch=1, method=name, role="candidate", point={"k": 1}, rtol=1e-7, decision="D1")
    o, z = solve(p, t, 20000, lambda: None)
    assert o.status == "complete" and z[1][0, -1] == pytest.approx(0.283662, abs=1e-5)
    assert solve(p, t, 2, lambda: None)[0].status == "cap"
    altered = z[1].copy()
    altered[:, 3] += 1
    assess(p, o, (z[0], altered), [z, z])
    assert o.verdict == "miss" and o.metrics["endpoint"] == 0


@pytest.mark.parametrize("method", ["log", "linear", "random", "lhs", "refine"])
def test_samples(method):
    p = plan()
    b = p.first.model_copy(update=dict(sampling=method, n=4, points=[]))
    assert sample(p, b) == sample(p, b) and len(sample(p, b)) == 4
    with pytest.raises(ValueError):
        sample(p, p.first.model_copy(update=dict(points=[{"k": 5}])))


@pytest.mark.parametrize("source", ["x.__class__", "u[1]", "bad(u)", "u**100", "__import__('os')"])
def test_bad(source):
    p = plan()
    p.rhs["u"] = source
    with pytest.raises(ValueError):
        system(p, {"k": 2})


def test_fixed_parameter_regression():
    from types import SimpleNamespace

    from aceagent.agent.planner import fixed_parameters, propose
    from aceagent.contracts import Budget
    from scripts.random_cases import generate

    case = next(generate(816331099))
    answer = case.plan.model_dump(exclude={"bounds", "rhs"})
    answer["first"]["points"] = [{}]
    model = SimpleNamespace(ask=lambda prompt, ctx: answer)
    task = case.task.model_copy(update={"model_kind": "ivp", "study": "comparison"})
    p = propose(model, task, Budget())
    assert p.bounds == {"k": (0.83, 0.83)} and p.first.points == [{"k": 0.83}]
    assert sample(p, p.first.model_copy(update={"points": []})) == [{"k": 0.83}]
    assert fixed_parameters("固定 k=-2.1e-2，z=3 固定", p.rhs) == {"k": -0.021}
    with pytest.raises(ValueError, match="唯一"):
        fixed_parameters("k=0.83 固定，固定 k=1", p.rhs)
    answer["bounds"] = {"k": [0, 1]}
    with pytest.raises(ValueError, match="冲突"):
        propose(model, task, Budget())
    answer["bounds"] = {}
    answer["first"]["points"] = [{"k": 1}]
    with pytest.raises(ValueError, match="超出范围"):
        propose(model, task, Budget())
    task.conditions = "d(0)=0.25,t=[0,5.2]"
    answer["first"]["points"] = [{}]
    with pytest.raises(ValueError, match="k 未声明"):
        propose(model, task, Budget())
