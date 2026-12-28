"""在规划前校验组合。只有实现了对应的验证流程才允许执行。"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class ModelSpec:
    label: str
    features: frozenset[str]
    outputs: tuple[str, ...]
    cost: int


MODELS = {
    "ivp": ModelSpec(
        "常微分方程初值", frozenset({"参数", "轨迹", "双参考", "算法成本"}), ("terminal", "peak_abs"), 3
    ),
    "bvp_1d": ModelSpec(
        "一维线性边值", frozenset({"参数", "嵌套网格", "三层验证"}), ("midpoint", "peak_abs"), 3
    ),
    "inventory": ModelSpec(
        "Python 库存仿真", frozenset({"参数", "守恒检查"}), ("shortage", "ending_stock"), 1
    ),
}
TASKS = {
    "comparison": ("算法比较", {"轨迹", "双参考", "算法成本"}),
    "convergence": ("网格收敛", {"嵌套网格", "三层验证"}),
    "exploration": ("参数探索", {"参数"}),
}
DEFAULTS = {"ivp": "comparison", "bvp_1d": "convergence", "inventory": "exploration"}
LEGACY = {"ivp": ("ivp", "comparison"), "bvp_1d": ("bvp_1d", "convergence")}
GAPS = {
    "inversion": "参数反演需要观测数据、损失函数和独立验证。",
    "multiobjective": "多目标优化需要目标方向、可行性判定和候选排序工具。",
    "external": "外部 Python 模型需要可信适配器、独立环境和异常恢复协议。仅支持内置库存仿真。",
}


def require(kind, study):
    if kind not in MODELS:
        raise ValueError(GAPS["external"])
    if study not in TASKS:
        raise ValueError(GAPS.get(study, "未知研究任务"))
    label, required = TASKS[study]
    gaps = required - MODELS[kind].features
    if gaps:
        raise ValueError(f"{MODELS[kind].label}暂不支持{label}，缺少{'、'.join(sorted(gaps))}。")


def detect(task):
    text = task.equations.strip()
    if text.lower().endswith(".py"):
        raise ValueError(GAPS["external"])
    if text.lower() in ("inventory", "库存仿真"):
        kind = "inventory"
    elif re.search(r"''|′′|″", text):
        kind = "bvp_1d"
    elif re.search(r"/\s*dt|['′]", text):
        kind = "ivp"
    else:
        raise ValueError("无法识别计算模型。请填写显式初值方程、一维边值方程或 inventory。")
    if task.model_kind != "auto" and task.model_kind != kind:
        raise ValueError("所选模型与输入不一致，请核对模型类型")
    study = task.study
    if study == "auto":
        goal = task.objective
        if re.search("参数反演|反演参数", goal):
            study = "inversion"
        elif "多目标优化" in goal:
            study = "multiobjective"
        elif re.search("参数探索|探索参数|响应曲线|扫描参数|参数扫描|探索.+[对随].+影响", goal):
            study = "exploration"
        elif "网格收敛" in goal:
            study = "convergence"
        elif "算法比较" in goal:
            study = "comparison"
        else:
            study = DEFAULTS[kind]
    require(kind, study)
    return kind, study


def axes(plan):
    key = getattr(plan, "domain", "ivp")
    return (plan.spec.kind, "exploration") if key == "exploration" else LEGACY[key]
