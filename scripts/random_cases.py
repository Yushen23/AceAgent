"""每次验收生成新的合成初值问题。用相同种子重建方程和校验数据。"""

import random
import secrets
from dataclasses import dataclass

import numpy as np

from aceagent.contracts import ExperimentPlan, ResearchTask
from tools.models.ode import equations

FAMILIES = ("logistic", "forced", "transfer", "riccati")


def choose_seed(value=None):
    return int(value) if value is not None else secrets.randbits(32)


@dataclass
class Case:
    family: str
    task: ResearchTask
    plan: ExperimentPlan

    def exact(self, t):
        start = next(iter(self.plan.initial.values()))
        k = self.plan.bounds["k"][0]
        if self.family == "logistic":
            return np.array([start / (start + (1 - start) * np.exp(-k * t))])
        if self.family == "forced":
            return np.array([start + (1 - np.cos(k * t)) / k])
        if self.family == "transfer":
            left = start * np.exp(-k * t)
            return np.array([left, k * t * left, start - left - k * t * left])
        if self.family == "riccati":
            return np.array([start / (1 + start * k * t)])
        raise ValueError(self.family)


def generate(seed):
    rng = random.Random(seed)
    for family in FAMILIES:
        a, b, c = rng.sample(list("abcdefghjlmnpqrsuvwxyz"), 3)
        k = rng.randint(15, 175) / 100
        initial = {a: rng.randint(10, 85) / 100}
        end = rng.randint(20, 65) / 10
        if family == "transfer":
            text = f"d{a}/dt=-k*{a}\nd{b}/dt=k*({a}-{b})\nd{c}/dt=k*{b}"
            initial.update({b: 0, c: 0})
        elif family == "forced":
            text = f"{a}'=sin(k*t)"
        elif family == "logistic":
            text = f"d{a}/dt=k*{a}*(1-{a})"
        else:
            text = f"{a}'=-k*{a}^2"
        names = rng.sample(["RK45", "DOP853", "BDF", "LSODA", "Radau"], 2)
        task = ResearchTask(
            equations=text,
            conditions=", ".join(f"{v}(0)={x}" for v, x in initial.items())
            + f", t=[0,{end}], k={k} 固定",
            objective=f"比较 {names[0]} 与 {names[1]} 的全网格偏差与成本，目标 1e-4。首批只测 {names[0]}，rtol=1e-7。按实测误差规划第二批，务必补测 {names[1]}，两轮后给出已测范围的结论。",
        )
        p = ExperimentPlan(
            rhs=equations(text),
            initial=initial,
            bounds={"k": [k, k]},
            time=(0, end),
            methods=names,
            coverage=dict(min_methods=2, required_methods=names, baseline=names[0]),
            strategy="比较两种方法",
            supervision="每批复审",
            acceptance="网格最大尺度化偏差不超过 1e-4",
            first=dict(methods=names[:1], points=[{"k": k}], rtol=1e-7, purpose="建立基线"),
        )
        yield Case(family, task, p)
