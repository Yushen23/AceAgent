import numpy as np


def sample(plan, batch):
    bounds = plan.bounds
    if batch.sampling == "explicit":
        if batch.ranges:
            raise ValueError("显式采样只填写 points")
        # 只有上下界相同的参数具备唯一取值，已提供的值仍须通过下方范围检查。
        fixed = {k: a for k, (a, b) in bounds.items() if a == b}
        pts = [{**fixed, **point} for point in batch.points or [{}]]
    else:
        if batch.points or not bounds:
            raise ValueError("生成采样时应有模型参数，points 必须为空")
        if not set(batch.ranges) <= bounds.keys():
            raise ValueError("未知采样轴")
        box = {**bounds, **batch.ranges}
        n = batch.n
        rng = np.random.default_rng(batch.seed)
        pts = [{} for _ in range(n)]
        for key, (a, b) in box.items():
            if not bounds[key][0] <= a <= b <= bounds[key][1]:
                raise ValueError("采样区间超出授权")
            if batch.sampling == "log":
                if a <= 0:
                    raise ValueError("对数采样需要正数区间")
                values = np.geomspace(a, b, n)
            elif batch.sampling == "linear":
                values = np.linspace(a, b, n)
            elif batch.sampling == "random":
                values = rng.uniform(a, b, n)
            elif batch.sampling == "lhs":
                values = a + (b - a) * (rng.permutation(n) + rng.random(n)) / n
            else:
                values = np.linspace(a, b, n + 2)[1:-1]
            for p, x in zip(pts, values):
                p[key] = float(x)
    if not pts:
        raise ValueError("请提供采样点")
    for p in pts:
        if p.keys() != bounds.keys() or any(not a <= p[k] <= b for k, (a, b) in bounds.items()):
            raise ValueError("参数缺失或超出范围")
    if len({tuple(sorted(p.items())) for p in pts}) != len(pts):
        raise ValueError("采样点重复，复测请用 repeats")
    return pts
