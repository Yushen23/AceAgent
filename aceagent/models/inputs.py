"""确定性读取单参数、初值、边界。模型提议不能重写用户方程。"""

import math
import re
from typing import Annotated, Literal

from pydantic import Field

from aceagent.contracts import Data
from tools.models.ode import FUNCS, equations, expression
from tools.solvers import boundary as fd

from .boundary import Problem


class Input(Data):
    parameter: str
    limits: tuple[float, float]


class Initial(Input):
    kind: Literal["ivp"] = "ivp"
    rhs: dict[str, str]
    initial: dict[str, float]
    time: tuple[float, float]


class Boundary(Input):
    kind: Literal["bvp_1d"] = "bvp_1d"
    problem: Problem

    def at(self, value):
        def bind(text):
            return re.sub(rf"\b{self.parameter}\b", f"({value!r})", text)

        return self.problem.model_copy(update=dict(q=bind(self.problem.q), f=bind(self.problem.f)))


class Inventory(Input):
    kind: Literal["inventory"] = "inventory"
    demand: list[float] = Field(min_length=2, max_length=365)


Spec = Annotated[Initial | Boundary | Inventory, Field(discriminator="kind")]
NUM = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"


def read(task, kind):
    text = (
        re.sub(r"\s+", "", task.conditions.replace("\n", ","))
        .replace("，", ",")
        .replace("∈", "=")
        .replace("−", "-")
    )
    ranges = list(re.finditer(rf"(?:^|[,;；])([A-Za-z]\w*)=\[({NUM}),({NUM})\](?=$|[,;；])", text))
    params = [r for r in ranges if r[1] not in ("t", "demand")]
    if len(params) != 1:
        raise ValueError("参数探索需要一个连续参数，如 k=[1,9]，其他常数请直接写入方程。")
    m = params[0]
    key = m[1]
    lo, hi = float(m[2]), float(m[3])
    if (
        not -1e12 <= lo < hi <= 1e12
        or key in ("N", "pi")
        or (kind == "bvp_1d" and key in ("u", "x"))
        or key in FUNCS
    ):
        raise ValueError("参数名冲突或区间无效")
    args = dict(parameter=key, limits=(lo, hi))
    rest = (text[: m.start()] + text[m.end() :]).strip(",;；")
    if kind == "inventory":
        match = re.fullmatch(r"demand=\[([^\]]+)\]", rest)
        if not match or lo < 0:
            raise ValueError("库存需非负补货范围和需求序列，如 demand=[3,8,4], k=[1,9]")
        demand = [float(v) for v in match[1].split(",")]
        if not all(0 <= v <= 1e9 for v in demand):
            raise ValueError("每日需求应为有限非负数，最多 1e9")
        return Inventory(**args, demand=demand)
    if not re.search(rf"\b{key}\b", task.equations):
        raise ValueError("模型未使用该参数")
    if kind == "bvp_1d":
        body = fd.parse(task.model_copy(update={"conditions": rest}), parameter=key)
        return Boundary(**args, problem=Problem(**body))
    rhs = equations(task.equations)
    if len(rhs) != 1:
        raise ValueError("当前参数探索仅支持单状态初值方程。多状态模型可选择算法比较。")
    var = next(iter(rhs))
    if var == key or var in ("t", "pi") or var in FUNCS:
        raise ValueError("状态名与参数或函数冲突")
    if not re.search(rf"\b{key}\b", rhs[var]):
        raise ValueError("方程右端未使用该参数")
    expression(rhs[var], {var, key, "pi", "t"})
    tm = re.search(rf"(?:^|[,;；])t=\[({NUM}),({NUM})\](?=$|[,;；])", rest)
    if not tm:
        raise ValueError("需时间窗 t=[0,1]")
    start, end = map(float, tm.groups())
    value = re.fullmatch(
        rf"{re.escape(var)}\(({NUM})\)=({NUM})", (rest[: tm.start()] + rest[tm.end() :]).strip(",;；")
    )
    if not value or float(value[1]) != start or not 0 < end - start <= 1e6 or not math.isfinite(start):
        raise ValueError(f"需明确初值和时间窗，如 {var}(0)=1, t=[0,1]")
    return Initial(**args, rhs=rhs, initial={var: float(value[2])}, time=(start, end))
