"""均匀网格、Dirichlet 边界、非负反应系数的标量线性边值问题。"""

import math
import re

import numpy as np
from scipy.linalg import solve_banded
from scipy.sparse import diags
from scipy.sparse.linalg import spsolve

from tools.models.ode import expression


def parse(task, parameter=None):
    text = (
        re.sub(r"\s+", "", task.equations)
        .replace("−", "-")
        .replace("″", "''")
        .replace("′", "'")
        .replace("π", "pi")
        .replace("×", "*")
    )
    m = re.fullmatch(r"-u''(?:\+(.+)\*u)?=([^=]+)", text)
    if not m:
        raise ValueError("边值问题请写 -u'' + (1+x)*u = sin(pi*x) 或 -u'' = f(x)，显式写乘号")
    q, f = m[1] or "0", m[2]
    depth = 0
    for i, c in enumerate(q):
        if c in "+-" and depth == 0 and i and q[i - 1] not in "eE":
            raise ValueError("反应系数含加减项时请用括号，如 (1+x)*u")
        depth += (c == "(") - (c == ")")
    for expr in (q, f):
        expression(expr, {"x", "pi"} | ({parameter} if parameter else set()))
    cond = re.sub(r"\s+", "", task.conditions).replace("−", "-")
    boundary = {}
    for segment in re.split(r"[,，;；]", cond):
        b = re.fullmatch(r"u\(([01])\)=([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)", segment)
        if not b or b[1] in boundary:
            raise ValueError("请仅提供两个数值边界，如 u(0)=0, u(1)=0。当前仅支持 [0,1]")
        boundary[b[1]] = float(b[2])
    if set(boundary) != {"0", "1"} or not all(map(math.isfinite, boundary.values())):
        raise ValueError("缺少有限的 u(0) 或 u(1)")
    return dict(q=q, f=f, left=boundary["0"], right=boundary["1"])


def resolved(problem, n):
    """已显式写成 k*pi*x 的频率需要在最粗层得到基本分辨。"""
    harmonics = re.findall(r"(?:sin|cos)\((\d+(?:\.\d+)?)\*pi\*x\)", problem.f + " " + problem.q)
    return n // 4 >= 4 * max(map(float, harmonics), default=0)


def analytic(problem):
    # 只识别可确认解析解的固定模板
    if problem.q != "0" or problem.left or problem.right:
        return None
    m = re.fullmatch(r"\(([1-9]\d{0,2})\*pi\)(?:\^|\*\*)2\*sin\(\1\*pi\*x\)", problem.f)
    return int(m[1]) if m else None


def assemble(problem, n):
    q, f = [expression(expr, {"x", "pi"}) for expr in (problem.q, problem.f)]
    x = np.linspace(0, 1, n + 1)
    try:
        vals = np.asarray([(q(env), f(env)) for env in (dict(x=float(z), pi=math.pi) for z in x[1:-1])])
    except (ValueError, ArithmeticError) as exc:
        raise ValueError("网格上的系数或右端项无定义") from exc
    if not np.isfinite(vals).all() or np.min(vals[:, 0]) < 0:
        raise ValueError("要求采样点上 q(x) 非负且右端有限")
    d = 2 * n * n + vals[:, 0]
    b = vals[:, 1].copy()
    b[0] += problem.left * n * n
    b[-1] += problem.right * n * n
    return d, -float(n * n), b, problem.left, problem.right


def banded(system):
    d, e, b, left, right = system
    a = np.zeros((3, len(d)))
    a[0, 1:] = a[2, :-1] = e
    a[1] = d
    return np.r_[left, solve_banded((1, 1), a, b), right]


def sparse(system):
    d, e, b, left, right = system
    matrix = diags([e, d, e], [-1, 0, 1], shape=(len(d), len(d)), format="csc")
    return np.r_[left, spsolve(matrix, b), right]


def check(system, nodes):
    d, e, b, left, right = system
    u = np.asarray(nodes)
    if u.shape != (len(d) + 2,) or not np.isfinite(u).all() or u[0] != left or u[-1] != right:
        raise ValueError("边界值、节点数量或有限性异常")
    defect = d * u[1:-1] - b
    defect[1:] += e * u[1:-2]
    defect[:-1] += e * u[2:-1]
    residual = float(np.max(np.abs(defect)) / max(1.0, np.max(np.abs(b))))
    if not math.isfinite(residual) or residual > 1e-8:
        raise ValueError("代数残差超限，禁止网格验收")
    return residual


def refine(previous, nodes):
    if len(previous) != 2:
        raise ValueError("缺少两级网格")
    a, b = previous
    if len(nodes) != 2 * len(b) - 1 or len(b) != 2 * len(a) - 1:
        raise ValueError("网格不嵌套")
    d1, d2 = (float(np.max(np.abs(c - f[::2]))) for c, f in ((a, b), (b, nodes)))
    metrics = dict(d1=d1, d2=d2)
    if min(d1, d2) <= 1e-12 * max(1.0, float(np.max(np.abs(nodes)))):
        return metrics
    order = math.log2(d1 / d2)
    metrics["order"] = order
    if 1.8 <= order <= 2.2:
        metrics["estimate"] = d2 / 3
    return metrics


def exact(problem, nodes):
    k = analytic(problem)
    if k is None:
        raise ValueError("没有已知解析对照")
    return float(np.max(np.abs(nodes - np.sin(k * np.pi * np.linspace(0, 1, len(nodes))))))
