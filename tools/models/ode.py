"""显式一阶方程组。只解释有限的数值运算，不执行模型产生的 Python。"""

import ast
import keyword
import math
import operator
import re

FUNCS = {
    k: getattr(math, k)
    for k in ("sin", "cos", "tan", "exp", "log", "sqrt", "tanh", "sinh", "cosh", "atan")
}
FUNCS["abs"] = abs
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def equations(text):
    result = {}
    for line in re.split(r"[;\n；]+", text.strip()):
        if not line.strip():
            continue
        match = re.fullmatch(r"\s*(?:d\s*(\w+)\s*/\s*dt|(\w+)\s*['′])\s*=\s*(.+?)\s*", line)
        if not match:
            raise ValueError("每行一个显式方程，例如 dx/dt = y 或 x' = y")
        k = match[1] or match[2]
        if k in result:
            raise ValueError("重复定义变量 " + k)
        result[k] = match[3].replace("^", "**").replace("−", "-").replace("×", "*")
    if not result:
        raise ValueError("缺少方程")
    return result


def expression(source, names):
    if len(source) > 500:
        raise ValueError("方程过长")
    try:
        tree = ast.parse(source.strip().replace("^", "**"), mode="eval")
    except (SyntaxError, RecursionError) as e:
        raise ValueError("公式语法无效，请显式书写乘号") from e
    if len(list(ast.walk(tree))) > 100 or "#" in source:
        raise ValueError("公式过长或含注释")

    def node(a):
        if isinstance(a, ast.Name):
            if a.id not in names:
                raise ValueError(
                    f"方程中的 {a.id} 未声明。请核对变量名，或在已知条件中写明参数范围或固定值。"
                )
            return lambda env: env[a.id]
        if isinstance(a, ast.Constant) and type(a.value) in (float, int) and abs(a.value) <= 1e15:
            return lambda env: float(a.value)
        if isinstance(a, ast.UnaryOp) and isinstance(a.op, (ast.USub, ast.UAdd)):
            f = node(a.operand)
            return (lambda e: -f(e)) if isinstance(a.op, ast.USub) else f
        if isinstance(a, ast.BinOp):
            left = node(a.left)
            if isinstance(a.op, ast.Pow):
                p = ast.literal_eval(a.right)
                if type(p) in (int, float) and abs(p) <= 32:
                    return lambda e: math.pow(left(e), p)
            if type(a.op) in OPS:
                r = node(a.right)
                return lambda e: OPS[type(a.op)](left(e), r(e))
        if (
            isinstance(a, ast.Call)
            and isinstance(a.func, ast.Name)
            and a.func.id in FUNCS
            and len(a.args) == 1
            and not a.keywords
        ):
            f = node(a.args[0])
            return lambda e: FUNCS[a.func.id](f(e))
        raise ValueError("不支持的运算或存在未声明的变量，请核对初值、参数与公式")

    return node(tree.body)


def system(plan, point):
    order = list(plan.rhs)
    symbols = order + list(plan.bounds)
    if len(set(symbols)) != len(symbols) or any(
        not s.isidentifier()
        or keyword.iskeyword(s)
        or s in FUNCS
        or s in ("t", "pi")
        or s.startswith("_")
        for s in symbols
    ):
        raise ValueError("变量和参数名必须唯一，不能与 t、pi 或函数名冲突")
    funcs = [expression(eq, symbols + ["t", "pi"]) for eq in plan.rhs.values()]

    def rhs(t, y):
        env = {"pi": math.pi, "t": float(t), **point, **dict(zip(order, map(float, y)))}
        values = [f(env) for f in funcs]
        if not all(map(math.isfinite, values)):
            raise ValueError("右端存在非有限值")
        return values

    return rhs, [plan.initial[k] for k in order]
