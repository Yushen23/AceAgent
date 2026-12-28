"""内置工具目录。工具明细同时用于方案提示和执行前校验。"""

METHODS = {
    "RK45": "显式自适应基线，刚性时可能代价高",
    "DOP853": "高精度显式法，适合非刚性",
    "Radau": "隐式配点法，可用于刚性",
    "BDF": "隐式多步法，可用于刚性",
    "LSODA": "自动切换 Adams / BDF",
}
SAMPLERS = {
    "explicit": "列出全部参数值，无参数时 [{}]",
    "linear": "按各轴同比例线性取点",
    "log": "正区间按各轴同比例对数取点",
    "random": "独立均匀随机采样",
    "lhs": "拉丁超立方分层抽样",
    "refine": "在指定局部区间内插入等距内点",
}
CATALOG = {
    "solvers": METHODS,
    "sampling": SAMPLERS,
    "verification": "双参考核对、全网格双边对照、初值和有限性检查",
    "analysis": "轨迹最大尺度化偏差、超标时刻、耗时中位数及右端调用统计",
}


def verify_methods(plan):
    for names in (plan.methods, plan.references):
        if len(set(names)) != len(names) or not set(names) <= METHODS.keys():
            raise ValueError("求解方法重复或未安装")
